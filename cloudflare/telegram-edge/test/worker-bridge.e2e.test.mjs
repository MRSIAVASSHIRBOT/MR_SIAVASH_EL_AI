import assert from "node:assert/strict";
import test from "node:test";
import { readFileSync } from "node:fs";
import { createHash, createHmac, randomBytes } from "node:crypto";
import { Script } from "node:vm";

import worker from "../src/index.js";

const OWNER_ID = 123456789;
const BRIDGE_SECRET = "bridge-development-secret-material-123456";

const SHARED_HMAC_VECTOR = JSON.parse(
  readFileSync(new URL("./fixtures/bridge-hmac-v1.json", import.meta.url), "utf8"),
);

const TEST_BOT_TOKEN = "DUMMY_BOT_TOKEN_FOR_LOCAL_E2E_TESTS";

function makeTelegramWebAppInitData(userId, botToken = TEST_BOT_TOKEN) {
  const values = {
    auth_date: String(Math.floor(Date.now() / 1000)),
    query_id: "AAEAAAE-test-query",
    signature: "test-signature-field",
    user: JSON.stringify({ id: userId, first_name: "Test Owner" }),
  };
  const check = Object.keys(values).sort().map(key => key + "=" + values[key]).join("\n");
  const secret = createHmac("sha256", "WebAppData").update(botToken).digest();
  const hash = createHmac("sha256", secret).update(check).digest("hex");
  return new URLSearchParams({ ...values, hash }).toString();
}

function makeSpatialWav(sampleRate = 8000, frames = 80) {
  const dataBytes = frames * 4;
  const bytes = new Uint8Array(44 + dataBytes);
  const view = new DataView(bytes.buffer);
  const putText = (offset, value) => {
    for (let index = 0; index < value.length; index += 1) {
      view.setUint8(offset + index, value.charCodeAt(index));
    }
  };
  putText(0, "RIFF");
  view.setUint32(4, bytes.byteLength - 8, true);
  putText(8, "WAVE");
  putText(12, "fmt ");
  view.setUint32(16, 16, true);
  view.setUint16(20, 1, true);
  view.setUint16(22, 2, true);
  view.setUint32(24, sampleRate, true);
  view.setUint32(28, sampleRate * 4, true);
  view.setUint16(32, 4, true);
  view.setUint16(34, 16, true);
  putText(36, "data");
  view.setUint32(40, dataBytes, true);
  return Buffer.from(bytes);
}

class InMemoryD1 {
  constructor() {
    this.processedUpdates = new Map();
    this.jobs = [];
    this.audioChoices = [];
    this.nonces = new Set();
    this.bridgeLastSeenAt = null;
    this.bridgeHubStatus = null;
  }

  prepare(statement) {
    const sql = statement.replace(/\s+/g, " ").trim();
    return {
      bind: (...values) => ({
        first: () => this.first(sql, values),
        run: () => this.run(sql, values),
      }),
    };
  }

  async first(sql, values) {
    const now = Math.floor(Date.now() / 1000);

    if (sql.startsWith("INSERT INTO telegram_processed_updates")) {
      const updateId = values[0];
      const current = this.processedUpdates.get(updateId);
      if (!current || (current.state !== "done" && current.leaseUntil < now)) {
        this.processedUpdates.set(updateId, {
          state: "processing",
          leaseUntil: now + 15,
        });
        return { update_id: updateId };
      }
      return null;
    }

    if (sql.startsWith("SELECT state FROM telegram_processed_updates")) {
      const current = this.processedUpdates.get(values[0]);
      return current ? { state: current.state } : null;
    }

    if (sql.startsWith("SELECT job_id FROM telegram_jobs")) {
      const job = this.jobs.find((item) => item.update_id === values[0]);
      return job ? { job_id: job.job_id } : null;
    }

    if (sql.startsWith("SELECT request_id, state, expires_at FROM telegram_audio_choices WHERE original_update_id")) {
      const choice = this.audioChoices.find((item) => item.original_update_id === values[0]);
      return choice ? {
        request_id: choice.request_id,
        state: choice.state,
        expires_at: choice.expires_at,
      } : null;
    }

    if (sql.startsWith("SELECT request_id, chat_id, telegram_user_id, payload_ciphertext, state, selected_profile, expires_at FROM telegram_audio_choices WHERE request_id")) {
      const choice = this.audioChoices.find((item) => item.request_id === values[0]);
      return choice ? {
        request_id: choice.request_id,
        chat_id: choice.chat_id,
        telegram_user_id: choice.telegram_user_id,
        payload_ciphertext: choice.payload_ciphertext,
        state: choice.state,
        selected_profile: choice.selected_profile,
        expires_at: choice.expires_at,
      } : null;
    }

    if (sql.startsWith("SELECT chat_id, telegram_user_id, selected_profile, state, expires_at FROM telegram_audio_choices WHERE request_id")) {
      const choice = this.audioChoices.find((item) => item.request_id === values[0]);
      return choice ? {
        chat_id: choice.chat_id,
        telegram_user_id: choice.telegram_user_id,
        selected_profile: choice.selected_profile,
        state: choice.state,
        expires_at: choice.expires_at,
      } : null;
    }

    if (sql.startsWith("SELECT chat_id, telegram_user_id, payload_ciphertext, output_delivered_at")) {
      const [jobId, leaseHash] = values;
      const job = this.jobs.find((item) => item.job_id === jobId);
      if (!job || job.state !== "leased" || job.lease_token_hash !== leaseHash || job.leaseUntil < now) return null;
      return {
        chat_id: job.chat_id,
        telegram_user_id: job.telegram_user_id,
        payload_ciphertext: job.payload_ciphertext,
        output_delivered_at: job.output_delivered_at ?? null,
        output_sha256: job.output_sha256 ?? null,
      };
    }

    if (sql.startsWith("UPDATE telegram_jobs SET lease_until=unixepoch()+?")) {
      const [leaseSeconds, jobId, leaseHash] = values;
      const job = this.jobs.find((item) => item.job_id === jobId);
      if (
        !job ||
        !["leased", "sending"].includes(job.state) ||
        job.lease_token_hash !== leaseHash ||
        job.leaseUntil < now ||
        job.quarantined_at != null
      ) return null;
      job.leaseUntil = now + leaseSeconds;
      job.updated_at = now;
      return { job_id: jobId };
    }

    if (sql.startsWith("INSERT INTO bridge_nonces")) {
      const nonceHash = values[0];
      if (this.nonces.has(nonceHash)) return null;
      this.nonces.add(nonceHash);
      return { nonce_hash: nonceHash };
    }

    if (sql.startsWith("UPDATE telegram_jobs SET state='leased'")) {
      const [leaseHash, maxAttempts] = values;
      const job = this.jobs.find((item) =>
        item.quarantined_at == null &&
        item.attempts < maxAttempts &&
        ((item.state === "pending" && item.leaseUntil <= now) ||
          (item.state === "leased" && item.leaseUntil < now))
      );
      if (!job) return null;
      job.state = "leased";
      job.leaseUntil = now + 60;
      job.lease_token_hash = leaseHash;
      job.attempts += 1;
      job.updated_at = now;
      return {
        job_id: job.job_id,
        chat_id: job.chat_id,
        telegram_user_id: job.telegram_user_id,
        payload_ciphertext: job.payload_ciphertext,
        attempts: job.attempts,
      };
    }

    if (sql.startsWith("UPDATE telegram_jobs SET state='sending'")) {
      const [jobId, leaseHash] = values;
      const job = this.jobs.find((item) => item.job_id === jobId);
      if (
        !job ||
        job.state !== "leased" ||
        job.lease_token_hash !== leaseHash ||
        job.leaseUntil < now
      ) {
        return null;
      }
      job.state = "sending";
      job.updated_at = now;
      return { chat_id: job.chat_id };
    }

    throw new Error("Unexpected D1 first() query: " + sql);
  }

  async run(sql, values) {
    const now = Math.floor(Date.now() / 1000);

    if (sql.startsWith("INSERT INTO bridge_runtime_status")) {
      this.bridgeLastSeenAt = now;
      return { meta: { changes: 1 } };
    }

    if (sql.startsWith("INSERT INTO bridge_hub_status")) {
      const [status, scopesJson, checkedAt] = values;
      this.bridgeHubStatus = { status, scopes_json: scopesJson, checked_at: checkedAt };
      return { meta: { changes: 1 } };
    }

    if (sql.startsWith("INSERT OR IGNORE INTO telegram_jobs")) {
      const [jobId, updateId, chatId, userId, ciphertext] = values;
      const duplicate = this.jobs.some((item) => item.update_id === updateId);
      const active = this.jobs.filter((item) =>
        item.quarantined_at == null &&
        (item.state === "pending" || item.state === "leased" || item.state === "sending")
      ).length;
      if (duplicate || active >= 1000) return { meta: { changes: 0 } };
      this.jobs.push({
        job_id: jobId,
        update_id: updateId,
        chat_id: chatId,
        telegram_user_id: userId,
        payload_ciphertext: ciphertext,
        state: "pending",
        leaseUntil: 0,
        lease_token_hash: null,
        attempts: 0,
        quarantined_at: null,
        quarantine_reason: null,
        output_delivered_at: null,
        output_sha256: null,
        created_at: now,
        updated_at: now,
      });
      return { meta: { changes: 1 } };
    }

    if (sql.startsWith("INSERT OR IGNORE INTO telegram_audio_choices")) {
      const [requestId, updateId, chatId, userId, ciphertext, ttlSeconds] = values;
      const duplicate = this.audioChoices.some((item) =>
        item.request_id === requestId || item.original_update_id === updateId
      );
      if (duplicate) return { meta: { changes: 0 } };
      this.audioChoices.push({
        request_id: requestId,
        original_update_id: updateId,
        chat_id: chatId,
        telegram_user_id: userId,
        payload_ciphertext: ciphertext,
        state: "pending",
        selected_profile: null,
        queued_update_id: null,
        expires_at: now + ttlSeconds,
        created_at: now,
        updated_at: now,
      });
      return { meta: { changes: 1 } };
    }

    if (sql.startsWith("UPDATE telegram_audio_choices SET state='web_ready'")) {
      const [profile, callbackUpdateId, requestId, chatId, userId] = values;
      const choice = this.audioChoices.find((item) => item.request_id === requestId);
      if (
        !choice ||
        choice.state !== "pending" ||
        choice.expires_at <= now ||
        choice.chat_id !== chatId ||
        choice.telegram_user_id !== userId
      ) return { meta: { changes: 0 } };
      Object.assign(choice, {
        state: "web_ready",
        selected_profile: profile,
        queued_update_id: callbackUpdateId,
        expires_at: now + 900,
        updated_at: now,
      });
      return { meta: { changes: 1 } };
    }

    if (sql.startsWith("UPDATE telegram_audio_choices SET state='processing'")) {
      const [requestId, chatId, userId] = values;
      const choice = this.audioChoices.find((item) => item.request_id === requestId);
      if (
        !choice ||
        choice.state !== "web_ready" ||
        choice.expires_at <= now ||
        choice.chat_id !== chatId ||
        choice.telegram_user_id !== userId
      ) return { meta: { changes: 0 } };
      Object.assign(choice, { state: "processing", updated_at: now });
      return { meta: { changes: 1 } };
    }

    if (sql.startsWith("UPDATE telegram_audio_choices SET state='done'")) {
      const choice = this.audioChoices.find((item) => item.request_id === values[0]);
      if (!choice || choice.state !== "processing") return { meta: { changes: 0 } };
      Object.assign(choice, { state: "done", updated_at: now });
      return { meta: { changes: 1 } };
    }

    if (sql.startsWith("UPDATE telegram_audio_choices SET state='expired'")) {
      const choice = this.audioChoices.find((item) => item.request_id === values[0]);
      if (!choice || !["processing", "web_ready"].includes(choice.state)) return { meta: { changes: 0 } };
      Object.assign(choice, { state: "expired", updated_at: now });
      return { meta: { changes: 1 } };
    }

    if (sql.startsWith("UPDATE telegram_processed_updates SET state='done'")) {
      const current = this.processedUpdates.get(values[0]);
      if (current) {
        current.state = "done";
        current.leaseUntil = 0;
      }
      return { meta: { changes: current ? 1 : 0 } };
    }

    if (sql.startsWith("UPDATE telegram_processed_updates SET state='retry'")) {
      const current = this.processedUpdates.get(values[0]);
      if (current && current.state === "processing") {
        current.state = "retry";
        current.leaseUntil = 0;
      }
      return { meta: { changes: current ? 1 : 0 } };
    }

    if (sql.startsWith("UPDATE telegram_jobs SET state='pending', quarantined_at=unixepoch(), quarantine_reason='delivery_unknown'")) {
      let changes = 0;
      for (const job of this.jobs) {
        if (job.quarantined_at == null && job.state === "sending" && job.leaseUntil < now) {
          Object.assign(job, {
            state: "pending",
            quarantined_at: now,
            quarantine_reason: "delivery_unknown",
            leaseUntil: 0,
            lease_token_hash: null,
            updated_at: now,
          });
          changes += 1;
        }
      }
      return { meta: { changes } };
    }

    if (sql.startsWith("UPDATE telegram_jobs SET state='pending', quarantined_at=unixepoch(), quarantine_reason='attempt_limit_exceeded'")) {
      const [maxAttempts] = values;
      let changes = 0;
      for (const job of this.jobs) {
        const eligible = (job.state === "pending" && job.leaseUntil <= now) ||
          (job.state === "leased" && job.leaseUntil < now);
        if (job.quarantined_at == null && job.attempts >= maxAttempts && eligible) {
          Object.assign(job, {
            state: "pending",
            quarantined_at: now,
            quarantine_reason: "attempt_limit_exceeded",
            leaseUntil: 0,
            lease_token_hash: null,
            updated_at: now,
          });
          changes += 1;
        }
      }
      return { meta: { changes } };
    }

    if (sql.startsWith("UPDATE telegram_jobs SET state='pending', quarantined_at=unixepoch(), quarantine_reason=?")) {
      const [reason, jobId, expectedState, leaseHash] = values;
      const job = this.jobs.find((item) => item.job_id === jobId);
      if (job && job.quarantined_at == null && job.state === expectedState && job.lease_token_hash === leaseHash) {
        Object.assign(job, {
          state: "pending",
          quarantined_at: now,
          quarantine_reason: reason,
          leaseUntil: 0,
          lease_token_hash: null,
          updated_at: now,
        });
        return { meta: { changes: 1 } };
      }
      return { meta: { changes: 0 } };
    }

    if (sql.startsWith("UPDATE telegram_jobs SET state='pending', lease_until=unixepoch()+?")) {
      const [retryAfter, jobId, leaseHash] = values;
      const job = this.jobs.find((item) => item.job_id === jobId);
      if (job && job.state === "sending" && job.lease_token_hash === leaseHash && job.quarantined_at == null) {
        Object.assign(job, {
          state: "pending",
          leaseUntil: now + retryAfter,
          lease_token_hash: null,
          updated_at: now,
        });
        return { meta: { changes: 1 } };
      }
      return { meta: { changes: 0 } };
    }

    if (sql.startsWith("UPDATE telegram_jobs SET state='leased', output_delivered_at=unixepoch()")) {
      const [digest, jobId, leaseHash] = values;
      const job = this.jobs.find((item) => item.job_id === jobId);
      if (
        job &&
        job.state === "sending" &&
        job.lease_token_hash === leaseHash &&
        job.quarantined_at == null &&
        job.output_delivered_at == null &&
        job.leaseUntil >= now
      ) {
        Object.assign(job, {
          state: "leased",
          output_delivered_at: now,
          output_sha256: digest,
          updated_at: now,
        });
        return { meta: { changes: 1 } };
      }
      return { meta: { changes: 0 } };
    }

    if (sql.startsWith("UPDATE telegram_jobs SET state='done'")) {
      const [jobId, leaseHash] = values;
      const job = this.jobs.find((item) => item.job_id === jobId);
      if (job && job.state === "sending" && job.lease_token_hash === leaseHash) {
        job.state = "done";
        job.leaseUntil = 0;
        job.lease_token_hash = null;
        job.updated_at = now;
      }
      return { meta: { changes: job ? 1 : 0 } };
    }

    throw new Error("Unexpected D1 run() query: " + sql);
  }
}

async function signedBridgeRequest(path, payload, nonce, secret = BRIDGE_SECRET) {
  const body = JSON.stringify(payload);
  const bodyBytes = new TextEncoder().encode(body);
  const digest = await crypto.subtle.digest("SHA-256", bodyBytes);
  const bodyHash = Array.from(new Uint8Array(digest), (value) =>
    value.toString(16).padStart(2, "0")
  ).join("");
  const timestamp = String(Math.floor(Date.now() / 1000));
  const message = [timestamp, nonce, "POST", path, bodyHash].join("\n");
  const key = await crypto.subtle.importKey(
    "raw",
    new TextEncoder().encode(secret),
    { name: "HMAC", hash: "SHA-256" },
    false,
    ["sign"],
  );
  const signature = await crypto.subtle.sign(
    "HMAC",
    key,
    new TextEncoder().encode(message),
  );
  const signatureHex = Array.from(new Uint8Array(signature), (value) =>
    value.toString(16).padStart(2, "0")
  ).join("");

  return new Request("https://edge.test" + path, {
    method: "POST",
    headers: {
      "content-type": "application/json",
      "X-Bridge-Timestamp": timestamp,
      "X-Bridge-Nonce": nonce,
      "X-Bridge-Signature": signatureHex,
    },
    body,
  });
}

async function signedBridgeBinaryRequest(path, bodyBytes, nonce, secret = BRIDGE_SECRET) {
  const digest = await crypto.subtle.digest("SHA-256", bodyBytes);
  const bodyHash = Array.from(new Uint8Array(digest), value => value.toString(16).padStart(2, "0")).join("");
  const timestamp = String(Math.floor(Date.now() / 1000));
  const message = [timestamp, nonce, "POST", path, bodyHash].join("\n");
  const key = await crypto.subtle.importKey(
    "raw",
    new TextEncoder().encode(secret),
    { name: "HMAC", hash: "SHA-256" },
    false,
    ["sign"],
  );
  const signature = await crypto.subtle.sign("HMAC", key, new TextEncoder().encode(message));
  const signatureHex = Array.from(new Uint8Array(signature), value => value.toString(16).padStart(2, "0")).join("");
  return new Request("https://edge.test" + path, {
    method: "POST",
    headers: {
      "content-type": "application/octet-stream",
      "X-Bridge-Timestamp": timestamp,
      "X-Bridge-Nonce": nonce,
      "X-Bridge-Signature": signatureHex,
    },
    body: bodyBytes,
  });
}

function makeFileFrame(metadata, document) {
  const header = new TextEncoder().encode(JSON.stringify(metadata));
  const bytes = new Uint8Array(4 + header.byteLength + document.byteLength);
  new DataView(bytes.buffer).setUint32(0, header.byteLength, false);
  bytes.set(header, 4);
  bytes.set(document, 4 + header.byteLength);
  return bytes;
}

async function withTelegramFileFetchMock(documentBytes, callback) {
  const previousFetch = globalThis.fetch;
  const telegramCalls = [];
  globalThis.fetch = async (input, init = {}) => {
    const url = new URL(String(input));
    assert.equal(url.hostname, "api.telegram.org");
    const method = url.pathname.split("/").pop();
    telegramCalls.push({ url, method, init });

    if (url.pathname.includes("/file/bot")) {
      assert.equal(init.redirect, "manual");
      return new Response(documentBytes, {
        status: 200,
        headers: { "content-length": String(documentBytes.byteLength) },
      });
    }
    if (method === "getFile") {
      const payload = JSON.parse(init.body);
      assert.equal(payload.file_id, "telegram-file-id-private");
      return Response.json({
        ok: true,
        result: {
          file_path: "documents/inbound.pdf",
          file_size: documentBytes.byteLength,
        },
      });
    }
    if (method === "sendDocument") {
      const form = init.body;
      const uploaded = form.get("document");
      telegramCalls[telegramCalls.length - 1].upload = {
        chat_id: form.get("chat_id"),
        caption: form.get("caption"),
        filename: uploaded?.name,
        bytes: new Uint8Array(await uploaded.arrayBuffer()),
      };
      return Response.json({ ok: true, result: { message_id: 992 } });
    }
    if (method === "sendMessage") {
      telegramCalls[telegramCalls.length - 1].payload = JSON.parse(init.body);
      return Response.json({ ok: true, result: { message_id: 991 } });
    }
    throw new Error("Unexpected Telegram API method in test: " + method);
  };
  try {
    return await callback(telegramCalls);
  } finally {
    globalThis.fetch = previousFetch;
  }
}

async function withTelegramFetchMock(callback) {
  const previousFetch = globalThis.fetch;
  const sentMessages = [];
  globalThis.fetch = async (input, init) => {
    const url = new URL(String(input));
    assert.equal(url.hostname, "api.telegram.org");
    assert.ok(url.pathname.endsWith("/sendMessage"));
    sentMessages.push(JSON.parse(init.body));
    return Response.json({ ok: true, result: { message_id: 991 } });
  };
  try {
    return await callback(sentMessages);
  } finally {
    globalThis.fetch = previousFetch;
  }
}

test("private owner update is deduplicated, encrypted, leased, and delivered through the signed bridge", async () => {
  const db = new InMemoryD1();
  const env = {
    TELEGRAM_BOT_TOKEN: "DUMMY_BOT_TOKEN_FOR_LOCAL_E2E_TESTS",
    TELEGRAM_WEBHOOK_SECRET: "W".repeat(32),
    TELEGRAM_WEBHOOK_URL: "https://edge.example.test/telegram/webhook",
    ALLOWED_TELEGRAM_USER_ID: String(OWNER_ID),
    BRIDGE_SHARED_SECRET: BRIDGE_SECRET,
    QUEUE_ENCRYPTION_KEY: randomBytes(32).toString("base64url"),
    DB: db,
  };

  await withTelegramFetchMock(async (sentMessages) => {
    const update = {
      update_id: 9001,
      message: {
        message_id: 42,
        from: { id: OWNER_ID },
        chat: { id: OWNER_ID, type: "private" },
        text: "/status",
      },
    };
    const webhookRequest = () => new Request(
      "https://edge.test/telegram/webhook",
      {
        method: "POST",
        headers: {
          "content-type": "application/json",
          "X-Telegram-Bot-Api-Secret-Token": env.TELEGRAM_WEBHOOK_SECRET,
        },
        body: JSON.stringify(update),
      },
    );

    const ingress = await worker.fetch(webhookRequest(), env);
    assert.equal(ingress.status, 200);
    assert.deepEqual(await ingress.json(), { ok: true });
    assert.equal(db.jobs.length, 1);
    assert.equal(db.jobs[0].state, "pending");
    assert.equal(db.jobs[0].payload_ciphertext.includes('"status"'), false);

    const duplicate = await worker.fetch(webhookRequest(), env);
    assert.equal(duplicate.status, 200);
    assert.deepEqual(await duplicate.json(), { ok: true, duplicate: true });
    assert.equal(db.jobs.length, 1);

    const pullResponse = await worker.fetch(
      await signedBridgeRequest(
        "/bridge/pull",
        {
          hub_status: {
            status: "authenticated",
            scopes: ["status:read", "tasks:read"],
            checked_at: Math.floor(Date.now() / 1000),
          },
        },
        "pull-nonce-00000000000001",
      ),
      env,
    );
    assert.equal(pullResponse.status, 200);
    const pulled = await pullResponse.json();
    assert.ok(Number.isInteger(db.bridgeLastSeenAt));
    assert.ok(Math.abs(Math.floor(Date.now() / 1000) - db.bridgeLastSeenAt) <= 2);
    assert.equal(db.bridgeHubStatus.status, "authenticated");
    assert.deepEqual(JSON.parse(db.bridgeHubStatus.scopes_json), ["status:read", "tasks:read"]);
    assert.equal(pulled.job.telegram_user_id, OWNER_ID);
    assert.equal(pulled.job.chat_id, OWNER_ID);
    assert.deepEqual(pulled.job.payload, { command: "status" });
    assert.match(pulled.job.lease_token, /^[a-f0-9]{64}$/);
    assert.equal(pulled.job.attempts, 1);
    assert.equal(db.jobs[0].state, "leased");

    const invalidHubStatus = await worker.fetch(
      await signedBridgeRequest(
        "/bridge/pull",
        {
          hub_status: {
            status: "authenticated",
            scopes: ["tasks:read"],
            checked_at: Math.floor(Date.now() / 1000),
          },
        },
        "pull-invalid-status-nonce-0001",
      ),
      env,
    );
    assert.equal(invalidHubStatus.status, 400);
    assert.equal(db.bridgeHubStatus.status, "authenticated");

    const completion = await worker.fetch(
      await signedBridgeRequest(
        "/bridge/complete",
        {
          job_id: pulled.job.job_id,
          lease_token: pulled.job.lease_token,
          reply: "Hub owner status: ready",
        },
        "complete-nonce-00000000001",
      ),
      env,
    );
    assert.equal(completion.status, 200);
    assert.deepEqual(await completion.json(), { ok: true });
    assert.equal(db.jobs[0].state, "done");
    assert.equal(db.jobs[0].lease_token_hash, null);
    assert.deepEqual(sentMessages, [{
      chat_id: OWNER_ID,
      text: "Hub owner status: ready",
      disable_web_page_preview: true,
    }]);

    const replay = await worker.fetch(
      await signedBridgeRequest("/bridge/pull", {}, "pull-nonce-00000000000001"),
      env,
    );
    assert.equal(replay.status, 401);
    assert.equal(db.jobs[0].state, "done");
    assert.equal(sentMessages.length, 1);
  });
});

test("Worker accepts the shared deterministic Python HMAC contract vector", async () => {
  const db = new InMemoryD1();
  const env = {
    BRIDGE_SHARED_SECRET: SHARED_HMAC_VECTOR.secret,
    QUEUE_ENCRYPTION_KEY: randomBytes(32).toString("base64url"),
    DB: db,
  };

  const originalDateNow = Date.now;
  Date.now = () => Number(SHARED_HMAC_VECTOR.timestamp) * 1000;
  try {
    const request = new Request(`https://edge.test${SHARED_HMAC_VECTOR.path}`, {
      method: SHARED_HMAC_VECTOR.method,
      headers: {
        "content-type": "application/json",
        "X-Bridge-Timestamp": SHARED_HMAC_VECTOR.timestamp,
        "X-Bridge-Nonce": SHARED_HMAC_VECTOR.nonce,
        "X-Bridge-Signature": SHARED_HMAC_VECTOR.signature,
      },
      body: SHARED_HMAC_VECTOR.body,
    });
    const response = await worker.fetch(request, env);

    assert.equal(response.status, 200);
    assert.deepEqual(await response.json(), { job: null });
    assert.equal(db.nonces.size, 1);
  } finally {
    Date.now = originalDateNow;
  }
});



test("owner PDF attachment crosses encrypted queue and signed binary bridge with at-most-once file delivery", async () => {
  const db = new InMemoryD1();
  const env = {
    TELEGRAM_BOT_TOKEN: "DUMMY_BOT_TOKEN_FOR_LOCAL_E2E_TESTS",
    TELEGRAM_WEBHOOK_SECRET: "W".repeat(32),
    TELEGRAM_WEBHOOK_URL: "https://edge.example.test/telegram/webhook",
    ALLOWED_TELEGRAM_USER_ID: String(OWNER_ID),
    BRIDGE_SHARED_SECRET: BRIDGE_SECRET,
    QUEUE_ENCRYPTION_KEY: randomBytes(32).toString("base64url"),
    DB: db,
  };
  const inputDocument = Buffer.from("%PDF-1.7\ninbound-pdf");
  const outputDocument = Buffer.from("%PDF-1.7\ncompressed-pdf");

  await withTelegramFileFetchMock(inputDocument, async (telegramCalls) => {
    const update = {
      update_id: 9010,
      message: {
        message_id: 47,
        from: { id: OWNER_ID },
        chat: { id: OWNER_ID, type: "private" },
        caption: "/pdfcompress",
        document: {
          file_id: "telegram-file-id-private",
          file_unique_id: "must-not-be-persisted",
          file_size: inputDocument.byteLength,
          file_name: "invoice.pdf",
          mime_type: "application/pdf",
        },
      },
    };
    const webhook = await worker.fetch(new Request("https://edge.test/telegram/webhook", {
      method: "POST",
      headers: {
        "content-type": "application/json",
        "X-Telegram-Bot-Api-Secret-Token": env.TELEGRAM_WEBHOOK_SECRET,
      },
      body: JSON.stringify(update),
    }), env);
    assert.equal(webhook.status, 200);
    assert.equal(db.jobs.length, 1);
    assert.equal(db.jobs[0].payload_ciphertext.includes("telegram-file-id-private"), false);
    assert.equal(db.jobs[0].payload_ciphertext.includes("invoice.pdf"), false);
    assert.equal(db.jobs[0].payload_ciphertext.includes("must-not-be-persisted"), false);
    assert.equal(telegramCalls[0].method, "sendMessage");
    assert.match(telegramCalls[0].payload.text, /صف امن ثبت شد/);

    const pull = await worker.fetch(
      await signedBridgeRequest("/bridge/pull", {}, "file-job-pull-nonce-00001"),
      env,
    );
    assert.equal(pull.status, 200);
    const job = (await pull.json()).job;
    assert.equal(job.telegram_user_id, OWNER_ID);
    assert.deepEqual(job.payload, {
      command: "file",
      file_id: "telegram-file-id-private",
      file_size: inputDocument.byteLength,
      caption: "/pdfcompress",
      media_kind: "document",
    });

    const download = await worker.fetch(
      await signedBridgeRequest(
        "/bridge/download",
        { job_id: job.job_id, lease_token: job.lease_token },
        "file-job-download-nonce-01",
      ),
      env,
    );
    assert.equal(download.status, 200);
    assert.equal(download.headers.get("content-type"), "application/octet-stream");
    const downloaded = new Uint8Array(await download.arrayBuffer());
    assert.deepEqual(Buffer.from(downloaded), inputDocument);
    const downloadedDigest = Array.from(
      new Uint8Array(await crypto.subtle.digest("SHA-256", downloaded)),
      byte => byte.toString(16).padStart(2, "0"),
    ).join("");
    assert.equal(download.headers.get("X-Bridge-Response-SHA256"), downloadedDigest);
    assert.equal(download.headers.get("cache-control"), "no-store");
    const responseTimestamp = download.headers.get("X-Bridge-Response-Timestamp");
    const responseNonce = download.headers.get("X-Bridge-Response-Nonce");
    assert.equal(responseNonce, "file-job-download-nonce-01");
    const responseMessage = [
      responseTimestamp,
      responseNonce,
      "RESPONSE",
      "POST",
      "/bridge/download",
      "200",
      "application/octet-stream",
      downloadedDigest,
    ].join("\n");
    const responseKey = await crypto.subtle.importKey(
      "raw",
      new TextEncoder().encode(BRIDGE_SECRET),
      { name: "HMAC", hash: "SHA-256" },
      false,
      ["sign"],
    );
    const expectedResponseSignature = await crypto.subtle.sign(
      "HMAC",
      responseKey,
      new TextEncoder().encode(responseMessage),
    );
    assert.equal(
      download.headers.get("X-Bridge-Response-Signature"),
      Array.from(new Uint8Array(expectedResponseSignature), byte => byte.toString(16).padStart(2, "0")).join(""),
    );

    const outputSha = Array.from(new Uint8Array(await crypto.subtle.digest("SHA-256", outputDocument)), b => b.toString(16).padStart(2, "0")).join("");
    const frame = makeFileFrame({
      caption: "نسخهٔ فشرده",
      filename: "compressed-9010.pdf",
      job_id: job.job_id,
      lease_token: job.lease_token,
      sha256: outputSha,
    }, outputDocument);
    const deliver = await worker.fetch(
      await signedBridgeBinaryRequest("/bridge/deliver", frame, "file-job-deliver-nonce-01"),
      env,
    );
    assert.equal(deliver.status, 200);
    assert.deepEqual(await deliver.json(), {
      ok: true,
      already_delivered: false,
      sha256: outputSha,
    });
    assert.equal(db.jobs[0].state, "leased");
    assert.ok(db.jobs[0].output_delivered_at);
    assert.equal(db.jobs[0].output_sha256, outputSha);
    const sentDocument = telegramCalls.find(call => call.method === "sendDocument");
    assert.ok(sentDocument);
    assert.equal(sentDocument.upload.chat_id, String(OWNER_ID));
    assert.equal(sentDocument.upload.filename, "compressed-9010.pdf");
    assert.equal(sentDocument.upload.caption, "نسخهٔ فشرده");
    assert.deepEqual(sentDocument.upload.bytes, new Uint8Array(outputDocument));

    const duplicateDelivery = await worker.fetch(
      await signedBridgeBinaryRequest("/bridge/deliver", frame, "file-job-deliver-nonce-02"),
      env,
    );
    assert.equal(duplicateDelivery.status, 200);
    assert.deepEqual(await duplicateDelivery.json(), {
      ok: true,
      already_delivered: true,
      sha256: outputSha,
    });
    assert.equal(telegramCalls.filter(call => call.method === "sendDocument").length, 1);

    const completed = await worker.fetch(
      await signedBridgeRequest(
        "/bridge/complete",
        {
          job_id: job.job_id,
          lease_token: job.lease_token,
          reply: "فایل فشرده شد.",
        },
        "file-job-complete-nonce-01",
      ),
      env,
    );
    assert.equal(completed.status, 200);
    assert.equal(db.jobs[0].state, "done");
    assert.equal(telegramCalls.filter(call => call.method === "sendDocument").length, 1);
    assert.equal(telegramCalls.filter(call => call.method === "sendMessage").length, 2);
  });
});


test("bridge file endpoints reject expired leases, unsigned requests and oversized Telegram files", async () => {
  const db = new InMemoryD1();
  const env = {
    TELEGRAM_BOT_TOKEN: "DUMMY_BOT_TOKEN_FOR_LOCAL_E2E_TESTS",
    TELEGRAM_WEBHOOK_SECRET: "W".repeat(32),
    TELEGRAM_WEBHOOK_URL: "https://edge.example.test/telegram/webhook",
    ALLOWED_TELEGRAM_USER_ID: String(OWNER_ID),
    BRIDGE_SHARED_SECRET: BRIDGE_SECRET,
    QUEUE_ENCRYPTION_KEY: randomBytes(32).toString("base64url"),
    DB: db,
  };
  await withTelegramFileFetchMock(Buffer.from("%PDF-1.7"), async (telegramCalls) => {
    const ingress = await worker.fetch(new Request("https://edge.test/telegram/webhook", {
      method: "POST",
      headers: {
        "content-type": "application/json",
        "X-Telegram-Bot-Api-Secret-Token": env.TELEGRAM_WEBHOOK_SECRET,
      },
      body: JSON.stringify({
        update_id: 9011,
        message: {
          from: { id: OWNER_ID },
          chat: { id: OWNER_ID, type: "private" },
          document: {
            file_id: "telegram-file-id-private",
            file_size: 10,
          },
        },
      }),
    }), env);
    assert.equal(ingress.status, 200);
    const pulled = await worker.fetch(
      await signedBridgeRequest("/bridge/pull", {}, "file-expired-pull-nonce-001"),
      env,
    );
    const job = (await pulled.json()).job;
    db.jobs[0].leaseUntil = Math.floor(Date.now() / 1000) - 1;

    const expired = await worker.fetch(
      await signedBridgeRequest("/bridge/download", {
        job_id: job.job_id,
        lease_token: job.lease_token,
      }, "file-expired-download-nonce"),
      env,
    );
    assert.equal(expired.status, 409);
    assert.equal(telegramCalls.filter(call => call.method === "getFile").length, 0);
  });
});


test("native runtime queues only owner-private attachment updates", async () => {
  const db = new InMemoryD1();
  const env = {
    TELEGRAM_BOT_TOKEN: "DUMMY_BOT_TOKEN_FOR_LOCAL_E2E_TESTS",
    TELEGRAM_WEBHOOK_SECRET: "W".repeat(32),
    TELEGRAM_WEBHOOK_URL: "https://edge.example.test/telegram/webhook",
    ALLOWED_TELEGRAM_USER_ID: String(OWNER_ID),
    BRIDGE_SHARED_SECRET: BRIDGE_SECRET,
    QUEUE_ENCRYPTION_KEY: randomBytes(32).toString("base64url"),
    DB: db,
    NATIVE_DB: db,
    AI: { run: async () => ({ response: "unused" }) },
    TELEGRAM_RUNTIME_MODE: "native",
  };
  const draftId = "12345678-1234-4234-8234-123456789abc";
  const importCaption = "/openmontageimport " + draftId;
  await withTelegramFetchMock(async (sentMessages) => {
    const makeRequest = (updateId, userId, chatId) => new Request("https://edge.test/telegram/webhook", {
      method: "POST",
      headers: {
        "content-type": "application/json",
        "X-Telegram-Bot-Api-Secret-Token": env.TELEGRAM_WEBHOOK_SECRET,
      },
      body: JSON.stringify({
        update_id: updateId,
        message: {
          from: { id: userId },
          chat: { id: chatId, type: "private" },
          caption: importCaption,
          document: { file_id: "file-id", file_size: 10 },
        },
      }),
    });
    const owner = await worker.fetch(makeRequest(9012, OWNER_ID, OWNER_ID), env);
    assert.equal(owner.status, 200);
    assert.equal(db.jobs.length, 1);
    const stranger = await worker.fetch(makeRequest(9013, OWNER_ID + 1, OWNER_ID + 1), env);
    assert.equal(stranger.status, 200);
    assert.equal(db.jobs.length, 1);
    assert.equal(sentMessages.length, 1);

    const pull = await worker.fetch(
      await signedBridgeRequest("/bridge/pull", {}, "openmontage-import-attachment-pull"),
      env,
    );
    assert.equal(pull.status, 200);
    const job = (await pull.json()).job;
    assert.deepEqual(job.payload, {
      command: "file",
      file_id: "file-id",
      file_size: 10,
      caption: importCaption,
      media_kind: "document",
    });
    assert.equal(job.telegram_user_id, OWNER_ID);
    assert.equal(job.chat_id, OWNER_ID);
  });
});


test("native runtime queues an owner-only OpenMontage export command through the signed bridge", async () => {
  const db = new InMemoryD1();
  const env = {
    TELEGRAM_BOT_TOKEN: "DUMMY_BOT_TOKEN_FOR_LOCAL_E2E_TESTS",
    TELEGRAM_WEBHOOK_SECRET: "W".repeat(32),
    TELEGRAM_WEBHOOK_URL: "https://edge.example.test/telegram/webhook",
    ALLOWED_TELEGRAM_USER_ID: String(OWNER_ID),
    BRIDGE_SHARED_SECRET: BRIDGE_SECRET,
    QUEUE_ENCRYPTION_KEY: randomBytes(32).toString("base64url"),
    DB: db,
    NATIVE_DB: db,
    AI: { run: async () => ({ response: "unused" }) },
    TELEGRAM_RUNTIME_MODE: "native",
  };
  const draftId = "12345678-1234-4234-8234-123456789abc";
  const command = "/openmontage " + draftId;
  await withTelegramFetchMock(async (sentMessages) => {
    const ingress = await worker.fetch(new Request("https://edge.test/telegram/webhook", {
      method: "POST",
      headers: {
        "content-type": "application/json",
        "X-Telegram-Bot-Api-Secret-Token": env.TELEGRAM_WEBHOOK_SECRET,
      },
      body: JSON.stringify({
        update_id: 9016,
        message: {
          from: { id: OWNER_ID },
          chat: { id: OWNER_ID, type: "private" },
          text: command,
        },
      }),
    }), env);
    assert.equal(ingress.status, 200);
    assert.equal(db.jobs.length, 1);
    assert.equal(sentMessages.length, 1);

    const pull = await worker.fetch(
      await signedBridgeRequest("/bridge/pull", {}, "openmontage-export-command-pull"),
      env,
    );
    assert.equal(pull.status, 200);
    const job = (await pull.json()).job;
    assert.equal(job.telegram_user_id, OWNER_ID);
    assert.equal(job.chat_id, OWNER_ID);
    assert.deepEqual(job.payload, { command: "dispatch", text: command });
  });
});


test("bridge file download rejects Telegram traversal paths before making a file request", async () => {
  const db = new InMemoryD1();
  const env = {
    TELEGRAM_BOT_TOKEN: "DUMMY_BOT_TOKEN_FOR_LOCAL_E2E_TESTS",
    TELEGRAM_WEBHOOK_SECRET: "W".repeat(32),
    TELEGRAM_WEBHOOK_URL: "https://edge.example.test/telegram/webhook",
    ALLOWED_TELEGRAM_USER_ID: String(OWNER_ID),
    BRIDGE_SHARED_SECRET: BRIDGE_SECRET,
    QUEUE_ENCRYPTION_KEY: randomBytes(32).toString("base64url"),
    DB: db,
  };
  const calls = [];
  const previousFetch = globalThis.fetch;
  globalThis.fetch = async (input, init = {}) => {
    const url = new URL(String(input));
    calls.push({ url, init });
    if (url.pathname.endsWith("/sendMessage")) {
      return Response.json({ ok: true, result: { message_id: 1 } });
    }
    if (url.pathname.endsWith("/getFile")) {
      return Response.json({
        ok: true,
        result: {
          file_path: "documents/../private.pdf",
          file_size: 10,
        },
      });
    }
    if (url.pathname.includes("/file/bot")) {
      assert.fail("unsafe Telegram file path must never be fetched");
    }
    throw new Error("Unexpected request");
  };
  try {
    const ingress = await worker.fetch(new Request("https://edge.test/telegram/webhook", {
      method: "POST",
      headers: {
        "content-type": "application/json",
        "X-Telegram-Bot-Api-Secret-Token": env.TELEGRAM_WEBHOOK_SECRET,
      },
      body: JSON.stringify({
        update_id: 9014,
        message: {
          from: { id: OWNER_ID },
          chat: { id: OWNER_ID, type: "private" },
          document: { file_id: "telegram-file-id-private", file_size: 10 },
        },
      }),
    }), env);
    assert.equal(ingress.status, 200);
    const pulled = await worker.fetch(
      await signedBridgeRequest("/bridge/pull", {}, "file-path-pull-nonce-01"),
      env,
    );
    const job = (await pulled.json()).job;
    const download = await worker.fetch(
      await signedBridgeRequest("/bridge/download", {
        job_id: job.job_id,
        lease_token: job.lease_token,
      }, "file-path-download-nonce"),
      env,
    );
    assert.equal(download.status, 502);
    assert.deepEqual(await download.json(), { error: "telegram_file_metadata_invalid" });
    assert.equal(calls.filter(call => call.url.pathname.endsWith("/getFile")).length, 1);
    assert.equal(calls.filter(call => call.url.pathname.includes("/file/bot")).length, 0);
  } finally {
    globalThis.fetch = previousFetch;
  }
});


test("Worker refuses an oversized attachment before queueing or downloading it", async () => {
  const db = new InMemoryD1();
  const env = {
    TELEGRAM_BOT_TOKEN: "DUMMY_BOT_TOKEN_FOR_LOCAL_E2E_TESTS",
    TELEGRAM_WEBHOOK_SECRET: "W".repeat(32),
    TELEGRAM_WEBHOOK_URL: "https://edge.example.test/telegram/webhook",
    ALLOWED_TELEGRAM_USER_ID: String(OWNER_ID),
    BRIDGE_SHARED_SECRET: BRIDGE_SECRET,
    QUEUE_ENCRYPTION_KEY: randomBytes(32).toString("base64url"),
    DB: db,
  };
  const calls = [];
  const previousFetch = globalThis.fetch;
  globalThis.fetch = async (input, init = {}) => {
    const url = new URL(String(input));
    calls.push(url.pathname);
    if (url.pathname.endsWith("/sendMessage")) {
      return Response.json({ ok: true, result: { message_id: 1 } });
    }
    throw new Error("Unexpected request");
  };
  try {
    const response = await worker.fetch(new Request("https://edge.test/telegram/webhook", {
      method: "POST",
      headers: {
        "content-type": "application/json",
        "X-Telegram-Bot-Api-Secret-Token": env.TELEGRAM_WEBHOOK_SECRET,
      },
      body: JSON.stringify({
        update_id: 9015,
        message: {
          from: { id: OWNER_ID },
          chat: { id: OWNER_ID, type: "private" },
          document: {
            file_id: "oversized-file-id",
            file_size: 20_000_001,
          },
        },
      }),
    }), env);
    assert.equal(response.status, 200);
    assert.equal(db.jobs.length, 0);
    assert.deepEqual(calls, ["/botDUMMY_BOT_TOKEN_FOR_LOCAL_E2E_TESTS/sendMessage"]);
  } finally {
    globalThis.fetch = previousFetch;
  }
});


test("audio choice opens an owner-authenticated Telegram Mini App and returns a WAV to the same chat", async () => {
  const db = new InMemoryD1();
  const sourceBytes = Buffer.from("ID3" + "bounded-mp3-source-fixture");
  const env = {
    TELEGRAM_BOT_TOKEN: TEST_BOT_TOKEN,
    TELEGRAM_WEBHOOK_SECRET: "W".repeat(32),
    TELEGRAM_WEBHOOK_URL: "https://edge.example.test/telegram/webhook",
    ALLOWED_TELEGRAM_USER_ID: String(OWNER_ID),
    BRIDGE_SHARED_SECRET: BRIDGE_SECRET,
    QUEUE_ENCRYPTION_KEY: randomBytes(32).toString("base64url"),
    DB: db,
    NATIVE_DB: db,
    AI: { run: async () => ({ response: "unused" }) },
    TELEGRAM_RUNTIME_MODE: "native",
  };
  const telegramCalls = [];
  const previousFetch = globalThis.fetch;
  globalThis.fetch = async (input, init = {}) => {
    const url = new URL(String(input));
    if (url.pathname.includes("/file/bot")) {
      telegramCalls.push({ method: "downloadFile", url: url.pathname });
      return new Response(sourceBytes, {
        status: 200,
        headers: { "content-length": String(sourceBytes.byteLength) },
      });
    }
    const method = url.pathname.split("/").pop();
    if (method === "sendDocument") {
      telegramCalls.push({
        method,
        chat_id: init.body.get("chat_id"),
        caption: init.body.get("caption"),
        document: init.body.get("document"),
      });
      return Response.json({ ok: true, result: { message_id: 992 } });
    }
    const payload = JSON.parse(init.body || "{}");
    telegramCalls.push({ method, payload });
    return Response.json({
      ok: true,
      result: method === "answerCallbackQuery" ? true : (
        method === "getFile"
          ? { file_path: "audio/original.mp3", file_size: sourceBytes.byteLength }
          : { message_id: 991 }
      ),
    });
  };

  const makeRequest = (body) => new Request("https://edge.test/telegram/webhook", {
    method: "POST",
    headers: {
      "content-type": "application/json",
      "X-Telegram-Bot-Api-Secret-Token": env.TELEGRAM_WEBHOOK_SECRET,
    },
    body: JSON.stringify(body),
  });

  try {
    const ingress = await worker.fetch(makeRequest({
      update_id: 9021,
      message: {
        from: { id: OWNER_ID },
        chat: { id: OWNER_ID, type: "private" },
        audio: { file_id: "owner-audio-id", file_size: sourceBytes.byteLength },
      },
    }), env);
    assert.equal(ingress.status, 200);
    assert.equal(db.jobs.length, 0);
    assert.equal(db.audioChoices.length, 1);
    assert.equal(db.audioChoices[0].state, "pending");

    const choiceMessage = telegramCalls.find(call =>
      call.method === "sendMessage" && call.payload.reply_markup?.inline_keyboard
    );
    assert.ok(choiceMessage);
    const choiceButtons = choiceMessage.payload.reply_markup.inline_keyboard.flat();
    assert.deepEqual(choiceButtons.map(button => button.text), ["3D", "8D"]);
    const choiceData = choiceButtons.find(button => button.text === "3D").callback_data;
    const requestId = db.audioChoices[0].request_id;

    const callback = await worker.fetch(makeRequest({
      update_id: 9022,
      callback_query: {
        id: "owner-select-3d",
        from: { id: OWNER_ID },
        message: { message_id: 991, chat: { id: OWNER_ID, type: "private" } },
        data: choiceData,
      },
    }), env);
    assert.equal(callback.status, 200);
    assert.equal(db.jobs.length, 0);
    assert.equal(db.audioChoices[0].state, "web_ready");
    assert.equal(db.audioChoices[0].selected_profile, "3d");

    const workbenchMessage = telegramCalls
      .filter(call => call.method === "sendMessage" && call.payload.reply_markup?.inline_keyboard)
      .at(-1);
    const workbenchButton = workbenchMessage.payload.reply_markup.inline_keyboard.flat()[0];
    assert.match(workbenchButton.text, /3D/);
    const workbenchUrl = new URL(workbenchButton.web_app.url);
    assert.equal(workbenchUrl.pathname, "/audio-workbench");
    assert.equal(workbenchUrl.searchParams.get("request_id"), requestId);
    assert.equal(workbenchUrl.searchParams.get("profile"), "3d");

    const page = await worker.fetch(new Request("https://edge.test/audio-workbench"), env);
    assert.equal(page.status, 200);
    const pageText = await page.text();
    const csp = page.headers.get("content-security-policy") || "";
    assert.match(csp, /media-src blob:/);
    assert.match(csp, /connect-src 'self'/);
    assert.match(pageText, /Telegram\.WebApp/);
    assert.match(pageText, /decodeAudioData/);
    assert.match(pageText, /renderSpatial/);
    assert.match(pageText, /inspectSourceDuration/);
    assert.match(pageText, /X-Audio-Profile/);
    const inlineScripts = [...pageText.matchAll(/<script>([\s\S]*?)<\/script>/g)];
    assert.equal(inlineScripts.length, 1);
    assert.doesNotThrow(() => new Script(inlineScripts[0][1], { filename: "telegram-audio-workbench.js" }));

    const invalidSource = await worker.fetch(new Request("https://edge.test/audio-workbench/source", {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ request_id: requestId, init_data: "forged" }),
    }), env);
    assert.equal(invalidSource.status, 401);
    assert.equal(telegramCalls.filter(call => call.method === "getFile").length, 0);

    const initData = makeTelegramWebAppInitData(OWNER_ID);
    const source = await worker.fetch(new Request("https://edge.test/audio-workbench/source", {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ request_id: requestId, init_data: initData }),
    }), env);
    assert.equal(source.status, 200);
    assert.equal(source.headers.get("X-Audio-Profile"), "3d");
    assert.deepEqual(Buffer.from(await source.arrayBuffer()), sourceBytes);
    assert.equal(telegramCalls.filter(call => call.method === "getFile").length, 1);
    assert.equal(telegramCalls.filter(call => call.method === "downloadFile").length, 1);

    const wav = makeSpatialWav();
    const invalidWav = await worker.fetch(new Request(
      "https://edge.test/audio-workbench/output?request_id=" + requestId,
      {
        method: "POST",
        headers: { "content-type": "application/octet-stream", "X-Telegram-Init-Data": initData },
        body: Buffer.from("not-a-wav"),
      },
    ), env);
    assert.equal(invalidWav.status, 415);
    assert.equal(db.audioChoices[0].state, "web_ready");

    const output = await worker.fetch(new Request(
      "https://edge.test/audio-workbench/output?request_id=" + requestId,
      {
        method: "POST",
        headers: { "content-type": "application/octet-stream", "X-Telegram-Init-Data": initData },
        body: wav,
      },
    ), env);
    assert.equal(output.status, 200);
    assert.deepEqual(await output.json(), {
      ok: true,
      profile: "3d",
      sample_rate: 8000,
      duration_seconds: 0.01,
    });
    assert.equal(db.audioChoices[0].state, "done");

    const deliveries = telegramCalls.filter(call => call.method === "sendDocument");
    assert.equal(deliveries.length, 1);
    assert.equal(deliveries[0].chat_id, String(OWNER_ID));
    assert.match(deliveries[0].caption, /سه‌بعدی/);
    assert.equal(deliveries[0].document.type, "audio/wav");
    assert.match(deliveries[0].document.name, /^spatial-3d-/);

    const replay = await worker.fetch(new Request(
      "https://edge.test/audio-workbench/output?request_id=" + requestId,
      {
        method: "POST",
        headers: { "content-type": "application/octet-stream", "X-Telegram-Init-Data": initData },
        body: wav,
      },
    ), env);
    assert.equal(replay.status, 409);
    assert.equal(telegramCalls.filter(call => call.method === "sendDocument").length, 1);
  } finally {
    globalThis.fetch = previousFetch;
  }
});

test("audio Mini App rejects expired choices and WebApp data belonging to another Telegram user", async () => {
  const db = new InMemoryD1();
  const env = {
    TELEGRAM_BOT_TOKEN: TEST_BOT_TOKEN,
    TELEGRAM_WEBHOOK_SECRET: "W".repeat(32),
    TELEGRAM_WEBHOOK_URL: "https://edge.example.test/telegram/webhook",
    ALLOWED_TELEGRAM_USER_ID: String(OWNER_ID),
    BRIDGE_SHARED_SECRET: BRIDGE_SECRET,
    QUEUE_ENCRYPTION_KEY: randomBytes(32).toString("base64url"),
    DB: db,
    NATIVE_DB: db,
    AI: { run: async () => ({ response: "unused" }) },
    TELEGRAM_RUNTIME_MODE: "native",
  };
  let fileDownloads = 0;
  const previousFetch = globalThis.fetch;
  globalThis.fetch = async (input, init = {}) => {
    const url = new URL(String(input));
    const method = url.pathname.split("/").pop();
    if (url.pathname.includes("/file/bot")) fileDownloads += 1;
    if (method === "sendMessage" || method === "answerCallbackQuery") {
      return Response.json({ ok: true, result: method === "answerCallbackQuery" ? true : { message_id: 1 } });
    }
    if (method === "getFile") {
      return Response.json({ ok: true, result: { file_path: "audio/original.mp3", file_size: 8 } });
    }
    throw new Error("Unexpected request");
  };

  const makeRequest = (body) => new Request("https://edge.test/telegram/webhook", {
    method: "POST",
    headers: {
      "content-type": "application/json",
      "X-Telegram-Bot-Api-Secret-Token": env.TELEGRAM_WEBHOOK_SECRET,
    },
    body: JSON.stringify(body),
  });

  try {
    await worker.fetch(makeRequest({
      update_id: 9031,
      message: {
        from: { id: OWNER_ID },
        chat: { id: OWNER_ID, type: "private" },
        voice: { file_id: "voice-id", file_size: 8 },
      },
    }), env);
    const firstChoice = db.audioChoices[0];
    const callbackData = "aud1:" + firstChoice.request_id + ":8d";
    await worker.fetch(makeRequest({
      update_id: 9032,
      callback_query: {
        id: "owner-select-8d",
        from: { id: OWNER_ID },
        message: { message_id: 1, chat: { id: OWNER_ID, type: "private" } },
        data: callbackData,
      },
    }), env);
    firstChoice.expires_at = Math.floor(Date.now() / 1000) - 1;
    const expired = await worker.fetch(new Request("https://edge.test/audio-workbench/source", {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({
        request_id: firstChoice.request_id,
        init_data: makeTelegramWebAppInitData(OWNER_ID),
      }),
    }), env);
    assert.equal(expired.status, 409);
    const otherOwner = await worker.fetch(new Request("https://edge.test/audio-workbench/source", {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({
        request_id: firstChoice.request_id,
        init_data: makeTelegramWebAppInitData(OWNER_ID + 1),
      }),
    }), env);
    assert.equal(otherOwner.status, 401);
    assert.equal(fileDownloads, 0);
  } finally {
    globalThis.fetch = previousFetch;
  }
});

test("native runtime offers the 3D/8D choice for audio files sent as documents", async () => {
  const db = new InMemoryD1();
  const env = {
    TELEGRAM_BOT_TOKEN: "DUMMY_BOT_TOKEN_FOR_LOCAL_E2E_TESTS",
    TELEGRAM_WEBHOOK_SECRET: "W".repeat(32),
    TELEGRAM_WEBHOOK_URL: "https://edge.example.test/telegram/webhook",
    ALLOWED_TELEGRAM_USER_ID: String(OWNER_ID),
    BRIDGE_SHARED_SECRET: BRIDGE_SECRET,
    QUEUE_ENCRYPTION_KEY: randomBytes(32).toString("base64url"),
    DB: db,
    NATIVE_DB: db,
    AI: { run: async () => ({ response: "unused" }) },
    TELEGRAM_RUNTIME_MODE: "native",
  };
  await withTelegramFetchMock(async (sentMessages) => {
    const response = await worker.fetch(new Request("https://edge.test/telegram/webhook", {
      method: "POST",
      headers: {
        "content-type": "application/json",
        "X-Telegram-Bot-Api-Secret-Token": env.TELEGRAM_WEBHOOK_SECRET,
      },
      body: JSON.stringify({
        update_id: 9029,
        message: {
          from: { id: OWNER_ID },
          chat: { id: OWNER_ID, type: "private" },
          document: {
            file_id: "owner-music-document",
            file_size: 4096,
            file_name: "track.mp3",
            mime_type: "audio/mpeg",
          },
        },
      }),
    }), env);
    assert.equal(response.status, 200);
    assert.equal(db.jobs.length, 0);
    assert.equal(db.audioChoices.length, 1);
    assert.deepEqual(
      sentMessages[0].reply_markup.inline_keyboard.flat().map(button => button.text),
      ["3D", "8D"],
    );
  });
});



test("bridge output accepts signature-checked WAV and sends it as audio/wav", async () => {
  const db = new InMemoryD1();
  const env = {
    TELEGRAM_BOT_TOKEN: "DUMMY_BOT_TOKEN_FOR_LOCAL_E2E_TESTS",
    TELEGRAM_WEBHOOK_SECRET: "W".repeat(32),
    TELEGRAM_WEBHOOK_URL: "https://edge.example.test/telegram/webhook",
    ALLOWED_TELEGRAM_USER_ID: String(OWNER_ID),
    BRIDGE_SHARED_SECRET: BRIDGE_SECRET,
    QUEUE_ENCRYPTION_KEY: randomBytes(32).toString("base64url"),
    DB: db,
  };
  const inputDocument = Buffer.from("%PDF-1.7\\ninbound-pdf");
  const wav = new Uint8Array([
    0x52,0x49,0x46,0x46, 0x24,0x00,0x00,0x00, 0x57,0x41,0x56,0x45,
    0x66,0x6d,0x74,0x20, 0x10,0x00,0x00,0x00, 0x01,0x00,0x02,0x00,
    0x80,0x3e,0x00,0x00, 0x00,0x7d,0x00,0x00, 0x04,0x00,0x10,0x00,
    0x64,0x61,0x74,0x61, 0x00,0x00,0x00,0x00,
  ]);
  await withTelegramFileFetchMock(inputDocument, async (telegramCalls) => {
    const update = {
      update_id: 9024,
      message: {
        message_id: 48,
        from: { id: OWNER_ID },
        chat: { id: OWNER_ID, type: "private" },
        caption: "/pdfcompress",
        document: {
          file_id: "telegram-file-id-private",
          file_unique_id: "must-not-be-persisted",
          file_size: inputDocument.byteLength,
          file_name: "input.pdf",
          mime_type: "application/pdf",
        },
      },
    };
    const ingress = await worker.fetch(new Request("https://edge.test/telegram/webhook", {
      method: "POST",
      headers: {
        "content-type": "application/json",
        "X-Telegram-Bot-Api-Secret-Token": env.TELEGRAM_WEBHOOK_SECRET,
      },
      body: JSON.stringify(update),
    }), env);
    assert.equal(ingress.status, 200);
    assert.equal(db.jobs.length, 1);
    assert.equal(telegramCalls[0].method, "sendMessage");
    assert.match(telegramCalls[0].payload.text, /صف امن ثبت شد/);

    const pulled = await worker.fetch(
      await signedBridgeRequest("/bridge/pull", {}, "wav-pull-nonce-0000000000009024"),
      env,
    );
    assert.equal(pulled.status, 200);
    const job = (await pulled.json()).job;
    assert.ok(job);
    assert.equal(job.telegram_user_id, OWNER_ID);
    assert.equal(job.payload.command, "file");
    const digest = createHash("sha256").update(wav).digest("hex");
    const frame = makeFileFrame({
      caption: "نسخهٔ Stereo فضایی · WAV",
      filename: "spatial-9024.wav",
      job_id: job.job_id,
      lease_token: job.lease_token,
      sha256: digest,
    }, wav);
    const delivered = await worker.fetch(
      await signedBridgeBinaryRequest("/bridge/deliver", frame, "wav-deliver-nonce-00000000009024"),
      env,
    );
    assert.equal(delivered.status, 200);
    assert.deepEqual(await delivered.json(), {
      ok: true, already_delivered: false, sha256: digest,
    });
    const uploaded = telegramCalls.find(call => call.method === "sendDocument");
    assert.ok(uploaded);
    assert.equal(uploaded.upload.filename, "spatial-9024.wav");
    assert.equal(uploaded.upload.bytes.length, wav.length);
  });
});
test("bridge refuses an expired lease and permits only a fresh lease token to complete the job", async () => {
  const db = new InMemoryD1();
  const env = {
    TELEGRAM_BOT_TOKEN: "DUMMY_BOT_TOKEN_FOR_LOCAL_E2E_TESTS",
    TELEGRAM_WEBHOOK_SECRET: "W".repeat(32),
    TELEGRAM_WEBHOOK_URL: "https://edge.example.test/telegram/webhook",
    ALLOWED_TELEGRAM_USER_ID: String(OWNER_ID),
    BRIDGE_SHARED_SECRET: BRIDGE_SECRET,
    QUEUE_ENCRYPTION_KEY: randomBytes(32).toString("base64url"),
    DB: db,
  };

  await withTelegramFetchMock(async (sentMessages) => {
    const update = {
      update_id: 9901,
      message: {
        message_id: 71,
        from: { id: OWNER_ID },
        chat: { id: OWNER_ID, type: "private" },
        text: "/status",
      },
    };
    const ingress = await worker.fetch(new Request("https://edge.test/telegram/webhook", {
      method: "POST",
      headers: {
        "content-type": "application/json",
        "X-Telegram-Bot-Api-Secret-Token": env.TELEGRAM_WEBHOOK_SECRET,
      },
      body: JSON.stringify(update),
    }), env);
    assert.equal(ingress.status, 200);
    assert.equal(db.jobs.length, 1);

    const firstPull = await worker.fetch(
      await signedBridgeRequest("/bridge/pull", {}, "lease-expiry-pull-nonce-0001"),
      env,
    );
    assert.equal(firstPull.status, 200);
    const firstJob = (await firstPull.json()).job;
    assert.ok(firstJob);
    assert.equal(firstJob.attempts, 1);

    db.jobs[0].leaseUntil = Math.floor(Date.now() / 1000) - 1;
    const staleCompletion = await worker.fetch(
      await signedBridgeRequest("/bridge/complete", {
        job_id: firstJob.job_id,
        lease_token: firstJob.lease_token,
        reply: "stale reply must not be delivered",
      }, "lease-expiry-complete-nonce-01"),
      env,
    );
    assert.equal(staleCompletion.status, 409);
    assert.deepEqual(sentMessages, []);

    const secondPull = await worker.fetch(
      await signedBridgeRequest("/bridge/pull", {}, "lease-expiry-pull-nonce-0002"),
      env,
    );
    assert.equal(secondPull.status, 200);
    const secondJob = (await secondPull.json()).job;
    assert.ok(secondJob);
    assert.equal(secondJob.job_id, firstJob.job_id);
    assert.equal(secondJob.attempts, 2);
    assert.notEqual(secondJob.lease_token, firstJob.lease_token);

    const completion = await worker.fetch(
      await signedBridgeRequest("/bridge/complete", {
        job_id: secondJob.job_id,
        lease_token: secondJob.lease_token,
        reply: "fresh lease accepted",
      }, "lease-expiry-complete-nonce-02"),
      env,
    );
    assert.equal(completion.status, 200);
    assert.equal(db.jobs[0].state, "done");
    assert.deepEqual(sentMessages, [{
      chat_id: OWNER_ID,
      text: "fresh lease accepted",
      disable_web_page_preview: true,
    }]);
  });
});

test("bridge quarantines a job after the bounded maximum number of lease attempts", async () => {
  const db = new InMemoryD1();
  const env = {
    TELEGRAM_BOT_TOKEN: "DUMMY_BOT_TOKEN_FOR_LOCAL_E2E_TESTS",
    TELEGRAM_WEBHOOK_SECRET: "W".repeat(32),
    TELEGRAM_WEBHOOK_URL: "https://edge.example.test/telegram/webhook",
    ALLOWED_TELEGRAM_USER_ID: String(OWNER_ID),
    BRIDGE_SHARED_SECRET: BRIDGE_SECRET,
    QUEUE_ENCRYPTION_KEY: randomBytes(32).toString("base64url"),
    DB: db,
  };

  const update = {
    update_id: 9902,
    message: {
      message_id: 72,
      from: { id: OWNER_ID },
      chat: { id: OWNER_ID, type: "private" },
      text: "/status",
    },
  };
  const ingress = await worker.fetch(new Request("https://edge.test/telegram/webhook", {
    method: "POST",
    headers: {
      "content-type": "application/json",
      "X-Telegram-Bot-Api-Secret-Token": env.TELEGRAM_WEBHOOK_SECRET,
    },
    body: JSON.stringify(update),
  }), env);
  assert.equal(ingress.status, 200);
  assert.equal(db.jobs.length, 1);

  for (let attempt = 1; attempt <= 5; attempt += 1) {
    const response = await worker.fetch(
      await signedBridgeRequest("/bridge/pull", {}, `attempt-limit-pull-nonce-${String(attempt).padStart(4, "0")}`),
      env,
    );
    assert.equal(response.status, 200);
    const result = await response.json();
    assert.ok(result.job);
    assert.equal(result.job.attempts, attempt);
    db.jobs[0].leaseUntil = Math.floor(Date.now() / 1000) - 1;
  }

  const exhausted = await worker.fetch(
    await signedBridgeRequest("/bridge/pull", {}, "attempt-limit-pull-nonce-final"),
    env,
  );
  assert.equal(exhausted.status, 200);
  assert.deepEqual(await exhausted.json(), { job: null });
  assert.equal(db.jobs[0].state, "pending");
  assert.ok(db.jobs[0].quarantined_at);
  assert.equal(db.jobs[0].quarantine_reason, "attempt_limit_exceeded");
  assert.equal(db.jobs[0].lease_token_hash, null);
});
