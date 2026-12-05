import assert from "node:assert/strict";
import test from "node:test";
import { createHash, createHmac, randomUUID } from "node:crypto";

import worker from "../src/index.js";

const WEBHOOK_URL =
  "https://mr-siavash-el-ai-edge-dev.mrsiavashirbot.workers.dev/telegram/webhook";

function createEnv() {
  return {
    TELEGRAM_BOT_TOKEN: `123456789:${"A".repeat(35)}`,
    TELEGRAM_WEBHOOK_SECRET: "W".repeat(32),
    TELEGRAM_WEBHOOK_URL: WEBHOOK_URL,
    WEBHOOK_SETUP_SECRET: "setup-secret-for-unit-tests-only-123456",
    ALLOWED_TELEGRAM_USER_ID: "123456789",
    DB: {
      prepare() {
        throw new Error("D1 should not be queried by webhook registration");
      },
    },
  };
}



function createMemoryD1() {
  const processedUpdates = new Map();
  const jobs = new Map();
  const nonces = new Map();
  const generationControls = new Map();
  const now = () => Math.floor(Date.now() / 1000);

  const DB = {
    prepare(sql) {
      const query = sql.replace(/\s+/g, " ").trim();

      return {
        bind(...values) {
          return {
            async first() {
              if (query.startsWith("INSERT INTO telegram_processed_updates") || query.startsWith("INSERT INTO native_processed_updates")) {
                const [updateId] = values;
                const existing = processedUpdates.get(updateId);
                if (
                  !existing ||
                  (existing.state !== "done" && existing.lease_until < now())
                ) {
                  processedUpdates.set(updateId, {
                    update_id: updateId,
                    state: "processing",
                    lease_until: now() + 15,
                    processed_at: null,
                  });
                  return { update_id: updateId };
                }
                return null;
              }

              if (query.startsWith("SELECT state FROM telegram_processed_updates") || query.startsWith("SELECT state FROM native_processed_updates")) {
                const [updateId] = values;
                const existing = processedUpdates.get(updateId);
                return existing ? { state: existing.state } : null;
              }

              if (query.startsWith("INSERT INTO bridge_nonces")) {
                const [nonceHash] = values;
                if (nonces.has(nonceHash)) return null;
                nonces.set(nonceHash, now() + 120);
                return { nonce_hash: nonceHash };
              }

              if (query.startsWith("SELECT COALESCE(SUM(CASE WHEN quarantined_at IS NULL")) {
                const active = [...jobs.values()].filter(item =>
                  item.quarantined_at == null && ["pending", "leased", "sending"].includes(item.state),
                );
                const pending = active.filter(item => item.state === "pending");
                const quarantined = [...jobs.values()].filter(item => item.quarantined_at != null);
                const oldest = pending.length
                  ? Math.min(...pending.map(item => item.created_at))
                  : null;
                return {
                  active_count: active.length,
                  pending_count: pending.length,
                  quarantined_count: quarantined.length,
                  oldest_pending_at: oldest,
                };
              }

              if (query.startsWith("UPDATE telegram_jobs SET state='leased'")) {
                const [leaseHash, maxAttempts] = values;
                const job = [...jobs.values()]
                  .filter(item =>
                    item.quarantined_at == null &&
                    item.attempts < maxAttempts &&
                    ((item.state === "pending" && item.lease_until <= now()) ||
                      (item.state === "leased" && item.lease_until < now())),
                  )
                  .sort((left, right) => left.created_at - right.created_at)[0];

                if (!job) return null;
                job.state = "leased";
                job.lease_until = now() + 60;
                job.lease_token_hash = leaseHash;
                job.attempts += 1;
                job.updated_at = now();
                return {
                  job_id: job.job_id,
                  chat_id: job.chat_id,
                  telegram_user_id: job.telegram_user_id,
                  payload_ciphertext: job.payload_ciphertext,
                  attempts: job.attempts,
                };
              }

              if (query.startsWith("UPDATE telegram_jobs SET state='sending'")) {
                const [jobId, leaseHash] = values;
                const job = jobs.get(jobId);
                if (
                  !job ||
                  job.state !== "leased" ||
                  job.lease_token_hash !== leaseHash ||
                  job.lease_until < now()
                ) {
                  return null;
                }
                job.state = "sending";
                job.updated_at = now();
                return { chat_id: job.chat_id };
              }

              throw new Error(`Unsupported test D1 first() query: ${query}`);
            },

            async run() {
              if (query.startsWith("UPDATE native_generation_controls SET state = 'stopped'")) {
                const [updatedAt, scope, chatId, threadId, draftId, expiresAfter] = values;
                const key = scope + ":" + chatId + ":" + threadId + ":" + draftId;
                const row = generationControls.get(key);
                if (!row || row.state !== "running" || row.expires_at <= expiresAfter) {
                  return { meta: { changes: 0 } };
                }
                row.state = "stopped";
                row.updated_at = updatedAt;
                return { meta: { changes: 1 } };
              }

              if (query.startsWith("UPDATE telegram_processed_updates SET state='done'") || query.startsWith("UPDATE native_processed_updates SET state='done'")) {
                const [updateId] = values;
                const row = processedUpdates.get(updateId);
                if (row) Object.assign(row, { state: "done", lease_until: 0, processed_at: now() });
                return { meta: { changes: row ? 1 : 0 } };
              }

              if (query.startsWith("UPDATE telegram_processed_updates SET state='retry'") || query.startsWith("UPDATE native_processed_updates SET state='retry'")) {
                const [updateId] = values;
                const row = processedUpdates.get(updateId);
                if (row?.state === "processing") Object.assign(row, { state: "retry", lease_until: now() });
                return { meta: { changes: row ? 1 : 0 } };
              }

              if (query.startsWith("INSERT OR IGNORE INTO telegram_jobs")) {
                const [jobId, updateId, chatId, userId, ciphertext] = values;
                const alreadyQueued = [...jobs.values()].some(job => job.update_id === updateId);
                const activeCount = [...jobs.values()].filter(job =>
                  job.quarantined_at == null && ["pending", "leased", "sending"].includes(job.state),
                ).length;
                if (alreadyQueued || activeCount >= 1000) return { meta: { changes: 0 } };
                jobs.set(jobId, {
                  job_id: jobId,
                  update_id: updateId,
                  chat_id: chatId,
                  telegram_user_id: userId,
                  payload_ciphertext: ciphertext,
                  state: "pending",
                  lease_until: 0,
                  lease_token_hash: null,
                  attempts: 0,
                  quarantined_at: null,
                  quarantine_reason: null,
                  created_at: now(),
                  updated_at: now(),
                });
                return { meta: { changes: 1 } };
              }

              if (query.startsWith("UPDATE telegram_jobs SET state='pending', quarantined_at=unixepoch(), quarantine_reason='delivery_unknown'")) {
                let changes = 0;
                for (const job of jobs.values()) {
                  if (job.quarantined_at == null && job.state === "sending" && job.lease_until < now()) {
                    Object.assign(job, {
                      state: "pending",
                      quarantined_at: now(),
                      quarantine_reason: "delivery_unknown",
                      lease_until: 0,
                      lease_token_hash: null,
                      updated_at: now(),
                    });
                    changes += 1;
                  }
                }
                return { meta: { changes } };
              }

              if (query.startsWith("UPDATE telegram_jobs SET state='pending', quarantined_at=unixepoch(), quarantine_reason='attempt_limit_exceeded'")) {
                const [maxAttempts] = values;
                let changes = 0;
                for (const job of jobs.values()) {
                  const eligible = (job.state === "pending" && job.lease_until <= now()) ||
                    (job.state === "leased" && job.lease_until < now());
                  if (job.quarantined_at == null && job.attempts >= maxAttempts && eligible) {
                    Object.assign(job, {
                      state: "pending",
                      quarantined_at: now(),
                      quarantine_reason: "attempt_limit_exceeded",
                      lease_until: 0,
                      lease_token_hash: null,
                      updated_at: now(),
                    });
                    changes += 1;
                  }
                }
                return { meta: { changes } };
              }

              if (query.startsWith("UPDATE telegram_jobs SET state='pending', quarantined_at=unixepoch(), quarantine_reason=?")) {
                const [reason, jobId, expectedState, leaseHash] = values;
                const job = jobs.get(jobId);
                if (
                  job &&
                  job.quarantined_at == null &&
                  job.state === expectedState &&
                  job.lease_token_hash === leaseHash
                ) {
                  Object.assign(job, {
                    state: "pending",
                    quarantined_at: now(),
                    quarantine_reason: reason,
                    lease_until: 0,
                    lease_token_hash: null,
                    updated_at: now(),
                  });
                  return { meta: { changes: 1 } };
                }
                return { meta: { changes: 0 } };
              }

              if (query.startsWith("UPDATE telegram_jobs SET state='pending', lease_until=unixepoch()+?")) {
                const [retryAfter, jobId, leaseHash] = values;
                const job = jobs.get(jobId);
                if (job && job.state === "sending" && job.lease_token_hash === leaseHash && job.quarantined_at == null) {
                  Object.assign(job, {
                    state: "pending",
                    lease_until: now() + retryAfter,
                    lease_token_hash: null,
                    updated_at: now(),
                  });
                  return { meta: { changes: 1 } };
                }
                return { meta: { changes: 0 } };
              }

              if (query.startsWith("UPDATE telegram_jobs SET state='done'")) {
                const [jobId, leaseHash] = values;
                const job = jobs.get(jobId);
                if (job?.state === "sending" && job.lease_token_hash === leaseHash) {
                  Object.assign(job, {
                    state: "done",
                    lease_until: 0,
                    lease_token_hash: null,
                    updated_at: now(),
                  });
                  return { meta: { changes: 1 } };
                }
                return { meta: { changes: 0 } };
              }

              throw new Error(`Unsupported test D1 run() query: ${query}`);
            },

            async all() {
              if (query.startsWith("SELECT")) return { results: [] };
              throw new Error(`Unsupported test D1 all() query: ${query}`);
            },
          };
        },

        async all() {
          if (query.startsWith("SELECT")) return { results: [] };
          throw new Error(`Unsupported test D1 all() query: ${query}`);
        },
      };
    },
  };

  return { DB, processedUpdates, jobs, nonces, generationControls };
}

async function signedBridgeRequest(env, path, body, options = {}) {
  const bodyText = JSON.stringify(body);
  const timestamp = options.timestamp || String(Math.floor(Date.now() / 1000));
  const nonce = options.nonce || `nonce-${randomUUID()}`;
  const bodyHash = createHash("sha256").update(bodyText).digest("hex");
  const message = [timestamp, nonce, "POST", path, bodyHash].join("\n");
  const signature = createHmac("sha256", env.BRIDGE_SHARED_SECRET)
    .update(message)
    .digest("hex");

  return {
    timestamp,
    nonce,
    request: new Request(`https://edge.test${path}`, {
      method: "POST",
      headers: {
        "content-type": "application/json",
        "X-Bridge-Timestamp": timestamp,
        "X-Bridge-Nonce": nonce,
        "X-Bridge-Signature": signature,
      },
      body: bodyText,
    }),
  };
}

function registrationRequest(env) {
  return new Request(
    "https://edge.test/admin/register-webhook",
    {
      method: "POST",
      headers: {
        Authorization: `Bearer ${env.WEBHOOK_SETUP_SECRET}`,
      },
    },
  );
}

async function withRuntimeMocks({ fetchImpl, logImpl }, callback) {
  const previousFetch = globalThis.fetch;
  const previousError = console.error;
  const previousLog = console.log;

  globalThis.fetch = fetchImpl;
  console.error = logImpl;
  console.log = logImpl;

  try {
    return await callback();
  } finally {
    globalThis.fetch = previousFetch;
    console.error = previousError;
    console.log = previousLog;
  }
}

test("webhook registration logs allowlisted network cause metadata without secrets", async () => {
  const env = createEnv();
  const logs = [];
  const cause = Object.assign(new Error("do not log this message"), {
    code: "EAI_AGAIN",
  });

  await withRuntimeMocks({
    fetchImpl: async () => {
      throw new TypeError("fetch failed", { cause });
    },
    logImpl: (...parts) => logs.push(parts.map(String).join(" ")),
  }, async () => {
    const response = await worker.fetch(registrationRequest(env), env);
    const body = await response.json();

    assert.equal(response.status, 502);
    assert.equal(body.error, "webhook_registration_failed");
    assert.equal(body.stage, "setWebhook");
    assert.equal(body.reason, "network");
  });

  const diagnosticLine = logs.find(line => line.includes("webhook_registration_failed"));
  assert.ok(diagnosticLine, "expected a structured webhook failure event");
  const diagnostic = JSON.parse(diagnosticLine);

  assert.equal(diagnostic.stage, "setWebhook");
  assert.equal(diagnostic.kind, "network");
  assert.equal(diagnostic.network_error_name, "Error");
  assert.equal(diagnostic.network_error_code, "EAI_AGAIN");

  const serialized = JSON.stringify(diagnostic);
  assert.equal(serialized.includes(env.TELEGRAM_BOT_TOKEN), false);
  assert.equal(serialized.includes(env.TELEGRAM_WEBHOOK_SECRET), false);
  assert.equal(serialized.includes(env.WEBHOOK_SETUP_SECRET), false);
  assert.equal(serialized.includes("do not log this message"), false);
});

test("webhook registration omits unrecognized network cause codes", async () => {
  const env = createEnv();
  const logs = [];
  const cause = Object.assign(new Error("sensitive provider detail"), {
    code: "TELEGRAM_BOT_TOKEN_SECRET",
  });

  await withRuntimeMocks({
    fetchImpl: async () => {
      throw new TypeError("fetch failed", { cause });
    },
    logImpl: (...parts) => logs.push(parts.map(String).join(" ")),
  }, async () => {
    const response = await worker.fetch(registrationRequest(env), env);
    assert.equal(response.status, 502);
  });

  const diagnosticLine = logs.find(line => line.includes("webhook_registration_failed"));
  assert.ok(diagnosticLine);
  const diagnostic = JSON.parse(diagnosticLine);

  assert.equal(diagnostic.network_error_code, null);
  assert.equal(JSON.stringify(diagnostic).includes("TELEGRAM_BOT_TOKEN_SECRET"), false);
  assert.equal(JSON.stringify(diagnostic).includes("sensitive provider detail"), false);
});

test("webhook registration verifies Telegram's read-back before returning success", async () => {
  const env = createEnv();
  const requests = [];

  await withRuntimeMocks({
    fetchImpl: async (input, init) => {
      const url = String(input);
      requests.push({ url, body: JSON.parse(init.body) });

      if (url.endsWith("/setWebhook")) {
        return Response.json({ ok: true, result: true });
      }

      if (url.endsWith("/getWebhookInfo")) {
        return Response.json({
          ok: true,
          result: {
            url: WEBHOOK_URL,
            pending_update_count: 0,
          },
        });
      }

      throw new Error("unexpected Telegram API method");
    },
    logImpl: () => {},
  }, async () => {
    const response = await worker.fetch(registrationRequest(env), env);
    const body = await response.json();

    assert.equal(response.status, 200);
    assert.equal(body.webhook_registered, true);
    assert.equal(body.webhook_url, WEBHOOK_URL);
    assert.equal(body.pending_update_count, 0);
  });

  assert.equal(requests.length, 2);
  assert.ok(requests[0].url.endsWith("/setWebhook"));
  assert.ok(requests[1].url.endsWith("/getWebhookInfo"));
  assert.equal(requests[0].body.url, WEBHOOK_URL);
  assert.equal(requests[0].body.drop_pending_updates, false);
  assert.deepEqual(requests[0].body.allowed_updates, ["message", "inline_query", "callback_query", "widget_query", "shared_widget_query", "guest_message", "stopped_message_generation"]);
});

test("queues allowlisted owner Hub commands and rejects bridge-only unsupported commands", async () => {
  const env = createEnv();
  const d1 = createMemoryD1();
  env.DB = d1.DB;
  env.BRIDGE_SHARED_SECRET = "bridge-shared-secret-for-tests-only-0123456789";
  env.QUEUE_ENCRYPTION_KEY = Buffer.alloc(32, 7).toString("base64url");

  const allowedUpdate = {
    update_id: 51002,
    message: {
      from: { id: 123456789 },
      chat: { id: 123456789, type: "private" },
      text: "/note work ai | review architecture",
    },
  };
  const allowedResponse = await worker.fetch(
    new Request("https://edge.test/telegram/webhook", {
      method: "POST",
      headers: {
        "content-type": "application/json",
        "X-Telegram-Bot-Api-Secret-Token": env.TELEGRAM_WEBHOOK_SECRET,
      },
      body: JSON.stringify(allowedUpdate),
    }),
    env,
  );

  assert.equal(allowedResponse.status, 200);
  assert.equal(d1.jobs.size, 1);
  const storedJob = [...d1.jobs.values()][0];
  assert.equal(storedJob.payload_ciphertext.includes("memory"), false);
  assert.equal(storedJob.payload_ciphertext.includes("بررسی"), false);

  const pullAuth = await signedBridgeRequest(env, "/bridge/pull", {});
  const pullResponse = await worker.fetch(pullAuth.request, env);
  assert.equal(pullResponse.status, 200);
  const pulled = await pullResponse.json();
  assert.deepEqual(pulled.job.payload, {
    command: "dispatch",
    text: "/note work ai | review architecture",
  });

  const unsupportedUpdate = {
    update_id: 51003,
    message: {
      from: { id: 123456789 },
      chat: { id: 123456789, type: "private" },
      text: "/taskwatch 12345678-1234-4234-8234-123456789abc",
    },
  };
  const telegramRequests = [];
  await withRuntimeMocks({
    fetchImpl: async (input, init) => {
      telegramRequests.push({ url: String(input), payload: JSON.parse(init.body) });
      return Response.json({ ok: true, result: { message_id: 78 } });
    },
    logImpl: () => {},
  }, async () => {
    const unsupportedResponse = await worker.fetch(
      new Request("https://edge.test/telegram/webhook", {
        method: "POST",
        headers: {
          "content-type": "application/json",
          "X-Telegram-Bot-Api-Secret-Token": env.TELEGRAM_WEBHOOK_SECRET,
        },
        body: JSON.stringify(unsupportedUpdate),
      }),
      env,
    );
    assert.equal(unsupportedResponse.status, 200);
  });

  assert.equal(d1.jobs.size, 1, "background-notification commands must not enter the bridge queue");
  assert.equal(telegramRequests.length, 1);
  assert.equal(telegramRequests[0].payload.text.includes("پشتیبانی نمی‌شود"), true);
});

test("queues the read-only doctor command for the configured owner", async () => {
  const env = createEnv();
  const d1 = createMemoryD1();
  env.DB = d1.DB;
  env.BRIDGE_SHARED_SECRET = "bridge-shared-secret-for-tests-only-0123456789";
  env.QUEUE_ENCRYPTION_KEY = Buffer.alloc(32, 7).toString("base64url");

  const response = await worker.fetch(
    new Request("https://edge.test/telegram/webhook", {
      method: "POST",
      headers: {
        "content-type": "application/json",
        "X-Telegram-Bot-Api-Secret-Token": env.TELEGRAM_WEBHOOK_SECRET,
      },
      body: JSON.stringify({
        update_id: 51005,
        message: {
          from: { id: 123456789 },
          chat: { id: 123456789, type: "private" },
          text: "/doctor",
        },
      }),
    }),
    env,
  );

  assert.equal(response.status, 200);
  assert.equal(d1.jobs.size, 1);
  const storedJob = [...d1.jobs.values()][0];
  assert.equal(storedJob.payload_ciphertext.includes("doctor"), false);

  const pullAuth = await signedBridgeRequest(env, "/bridge/pull", {});
  const pullResponse = await worker.fetch(pullAuth.request, env);
  assert.equal(pullResponse.status, 200);
  const pulled = await pullResponse.json();
  assert.deepEqual(pulled.job.payload, {
    command: "dispatch",
    text: "/doctor",
  });
});

test("help advertises supported owner commands and excludes unavailable bridge features", async () => {
  const env = createEnv();
  const database = createMemoryD1();
  assert.equal(typeof database.DB.prepare, "function");
  env.DB = database.DB;
  const telegramRequests = [];

  await withRuntimeMocks({
    fetchImpl: async (input, init) => {
      const url = String(input);
      const payload = JSON.parse(init.body);
      telegramRequests.push({ url, payload });
      assert.ok(url.endsWith("/sendMessage"));
      return Response.json({ ok: true, result: { message_id: 79 } });
    },
    logImpl: () => {},
  }, async () => {
    const response = await worker.fetch(
      new Request("https://edge.test/telegram/webhook", {
        method: "POST",
        headers: {
          "content-type": "application/json",
          "X-Telegram-Bot-Api-Secret-Token": env.TELEGRAM_WEBHOOK_SECRET,
        },
        body: JSON.stringify({
          update_id: 51004,
          message: {
            from: { id: 123456789 },
            chat: { id: 123456789, type: "private" },
            text: "/help",
          },
        }),
      }),
      env,
    );
    assert.equal(response.status, 200);
    assert.deepEqual(await response.json(), { ok: true });
  });

  assert.equal(telegramRequests.length, 1);
  const help = telegramRequests[0].payload.text;
  for (const command of ["/doctor", "/memory", "/note", "/notes", "/task", "/agentplan", "/taskplanrun", "/taskplanspauseall", "/taskplansresumeall", "/taskplanevaluate", "/videoproviders"]) {
    assert.ok(help.includes(command), `help should advertise ${command}`);
  }
  for (const command of ["/taskwatch", "/taskplanwatch", "/videorenderdownload"]) {
    assert.equal(help.includes(command), false, `help must not advertise unavailable ${command}`);
  }
});

test("readiness rejects a missing or invalid environment-specific webhook URL", async () => {
  const invalidValues = [
    undefined,
    "not-a-url",
    "http://edge-dev.example.test/telegram/webhook",
    "https://edge-dev.example.test/wrong-path",
    "https://edge-dev.example.test/telegram/webhook?unexpected=1",
    "https://edge-dev.example.test/telegram/webhook?",
    "https://edge-dev.example.test/telegram/webhook#fragment",
    "https://edge-dev.example.test/telegram/webhook#",
  ];

  for (const value of invalidValues) {
    const env = createEnv();
    if (value === undefined) {
      delete env.TELEGRAM_WEBHOOK_URL;
    } else {
      env.TELEGRAM_WEBHOOK_URL = value;
    }

    const response = await worker.fetch(
      new Request("https://edge.test/ready"),
      env,
    );

    assert.equal(response.status, 503, `expected URL to be rejected: ${String(value)}`);
    assert.equal((await response.json()).status, "not_ready");
  }
});

test("queues an owner command, authenticates bridge pulls, and completes a fenced Telegram reply", async () => {
  const env = createEnv();
  const d1 = createMemoryD1();
  env.DB = d1.DB;
  env.BRIDGE_SHARED_SECRET = "bridge-shared-secret-for-tests-only-0123456789";
  env.QUEUE_ENCRYPTION_KEY = Buffer.alloc(32, 7).toString("base64url");

  const telegramRequests = [];
  await withRuntimeMocks({
    fetchImpl: async (input, init) => {
      const url = String(input);
      const payload = JSON.parse(init.body);
      telegramRequests.push({ url, payload });
      assert.ok(url.endsWith("/sendMessage"), "only the final Telegram reply should leave the Worker");
      return Response.json({ ok: true, result: { message_id: 77 } });
    },
    logImpl: () => {},
  }, async () => {
    const update = {
      update_id: 51001,
      message: {
        from: { id: 123456789 },
        chat: { id: 123456789, type: "private" },
        text: "/status",
      },
    };
    const webhookResponse = await worker.fetch(
      new Request("https://edge.test/telegram/webhook", {
        method: "POST",
        headers: {
          "content-type": "application/json",
          "X-Telegram-Bot-Api-Secret-Token": env.TELEGRAM_WEBHOOK_SECRET,
        },
        body: JSON.stringify(update),
      }),
      env,
    );

    assert.equal(webhookResponse.status, 200);
    assert.deepEqual(await webhookResponse.json(), { ok: true });
    assert.equal(d1.processedUpdates.get(51001).state, "done");
    assert.equal(d1.jobs.size, 1);

    const duplicateWebhookResponse = await worker.fetch(
      new Request("https://edge.test/telegram/webhook", {
        method: "POST",
        headers: {
          "content-type": "application/json",
          "X-Telegram-Bot-Api-Secret-Token": env.TELEGRAM_WEBHOOK_SECRET,
        },
        body: JSON.stringify(update),
      }),
      env,
    );
    assert.equal(duplicateWebhookResponse.status, 200);
    assert.deepEqual(await duplicateWebhookResponse.json(), { ok: true, duplicate: true });
    assert.equal(d1.jobs.size, 1, "a repeated Telegram update must not create another job");

    const storedJob = [...d1.jobs.values()][0];
    assert.equal(storedJob.state, "pending");
    assert.equal(storedJob.payload_ciphertext.includes("status"), false);
    assert.equal(storedJob.payload_ciphertext.includes("command"), false);

    const firstPullAuth = await signedBridgeRequest(env, "/bridge/pull", {});
    const firstPullResponse = await worker.fetch(firstPullAuth.request, env);
    assert.equal(firstPullResponse.status, 200);
    const firstPullBody = await firstPullResponse.json();
    assert.equal(firstPullBody.job.payload.command, "status");
    assert.equal(firstPullBody.job.job_id, storedJob.job_id);
    assert.equal(firstPullBody.job.chat_id, 123456789);
    assert.equal(firstPullBody.job.telegram_user_id, 123456789);
    assert.equal(firstPullBody.job.attempts, 1);
    assert.equal(typeof firstPullBody.job.lease_token, "string");
    assert.equal("payload_ciphertext" in firstPullBody.job, false);

    const replayAuth = await signedBridgeRequest(env, "/bridge/pull", {}, {
      timestamp: firstPullAuth.timestamp,
      nonce: firstPullAuth.nonce,
    });
    const replayResponse = await worker.fetch(replayAuth.request, env);
    assert.equal(replayResponse.status, 401, "a signed nonce must be single-use");

    const wrongLeaseAuth = await signedBridgeRequest(env, "/bridge/complete", {
      job_id: storedJob.job_id,
      lease_token: "wrong-lease-token-".repeat(4),
      reply: "This must not be delivered",
    });
    const wrongLeaseResponse = await worker.fetch(wrongLeaseAuth.request, env);
    assert.equal(wrongLeaseResponse.status, 409);
    assert.equal(telegramRequests.length, 0);

    storedJob.lease_until = 0;
    const expiredLeaseAuth = await signedBridgeRequest(env, "/bridge/complete", {
      job_id: storedJob.job_id,
      lease_token: firstPullBody.job.lease_token,
      reply: "An expired lease must not deliver",
    });
    const expiredLeaseResponse = await worker.fetch(expiredLeaseAuth.request, env);
    assert.equal(expiredLeaseResponse.status, 409);
    assert.equal(telegramRequests.length, 0);

    const secondPullAuth = await signedBridgeRequest(env, "/bridge/pull", {});
    const secondPullResponse = await worker.fetch(secondPullAuth.request, env);
    assert.equal(secondPullResponse.status, 200);
    const secondPullBody = await secondPullResponse.json();
    assert.equal(secondPullBody.job.attempts, 2);
    assert.notEqual(secondPullBody.job.lease_token, firstPullBody.job.lease_token);

    const completionAuth = await signedBridgeRequest(env, "/bridge/complete", {
      job_id: storedJob.job_id,
      lease_token: secondPullBody.job.lease_token,
      reply: "HUB is operational",
    });
    const completionResponse = await worker.fetch(completionAuth.request, env);
    assert.equal(completionResponse.status, 200);
    assert.deepEqual(await completionResponse.json(), { ok: true });
    assert.equal(storedJob.state, "done");
    assert.equal(storedJob.lease_token_hash, null);
    assert.equal(telegramRequests.length, 1);
    assert.deepEqual(telegramRequests[0].payload, {
      chat_id: 123456789,
      text: "HUB is operational",
      disable_web_page_preview: true,
    });

    const duplicateCompletionAuth = await signedBridgeRequest(env, "/bridge/complete", {
      job_id: storedJob.job_id,
      lease_token: secondPullBody.job.lease_token,
      reply: "This must not be sent twice",
    });
    const duplicateCompletionResponse = await worker.fetch(duplicateCompletionAuth.request, env);
    assert.equal(duplicateCompletionResponse.status, 409);
    assert.equal(telegramRequests.length, 1);

    const emptyPullAuth = await signedBridgeRequest(env, "/bridge/pull", {});
    const emptyPullResponse = await worker.fetch(emptyPullAuth.request, env);
    assert.equal(emptyPullResponse.status, 200);
    assert.deepEqual(await emptyPullResponse.json(), { job: null });
  });
});

test("does not enqueue commands from a Telegram user other than the configured owner", async () => {
  const env = createEnv();
  const d1 = createMemoryD1();
  env.DB = d1.DB;
  env.BRIDGE_SHARED_SECRET = "bridge-shared-secret-for-tests-only-0123456789";
  env.QUEUE_ENCRYPTION_KEY = Buffer.alloc(32, 7).toString("base64url");

  const response = await worker.fetch(
    new Request("https://edge.test/telegram/webhook", {
      method: "POST",
      headers: {
        "content-type": "application/json",
        "X-Telegram-Bot-Api-Secret-Token": env.TELEGRAM_WEBHOOK_SECRET,
      },
      body: JSON.stringify({
        update_id: 51002,
        message: {
          from: { id: 987654321 },
          chat: { id: 987654321, type: "private" },
          text: "/status",
        },
      }),
    }),
    env,
  );

  assert.equal(response.status, 200);
  assert.equal(d1.processedUpdates.get(51002).state, "done");
  assert.equal(d1.jobs.size, 0);

  const doctorResponse = await worker.fetch(
    new Request("https://edge.test/telegram/webhook", {
      method: "POST",
      headers: {
        "content-type": "application/json",
        "X-Telegram-Bot-Api-Secret-Token": env.TELEGRAM_WEBHOOK_SECRET,
      },
      body: JSON.stringify({
        update_id: 51006,
        message: {
          from: { id: 987654321 },
          chat: { id: 987654321, type: "private" },
          text: "/doctor",
        },
      }),
    }),
    env,
  );

  assert.equal(doctorResponse.status, 200);
  assert.equal(d1.processedUpdates.get(51006).state, "done");
  assert.equal(d1.jobs.size, 0, "the doctor command must remain owner-only");
});

test("ambiguous Telegram API failures quarantine the job instead of retrying a possibly delivered reply", async () => {
  const env = createEnv();
  const d1 = createMemoryD1();
  env.DB = d1.DB;
  env.BRIDGE_SHARED_SECRET = "bridge-shared-secret-for-tests-only-0123456789";
  env.QUEUE_ENCRYPTION_KEY = Buffer.alloc(32, 7).toString("base64url");

  const telegramRequests = [];
  await withRuntimeMocks({
    fetchImpl: async (input, init) => {
      telegramRequests.push({
        url: String(input),
        payload: JSON.parse(init.body),
      });
      return Response.json({ ok: false, error_code: 503 }, { status: 503 });
    },
    logImpl: () => {},
  }, async () => {
    const update = {
      update_id: 51003,
      message: {
        from: { id: 123456789 },
        chat: { id: 123456789, type: "private" },
        text: "/tasks",
      },
    };
    const webhookResponse = await worker.fetch(
      new Request("https://edge.test/telegram/webhook", {
        method: "POST",
        headers: {
          "content-type": "application/json",
          "X-Telegram-Bot-Api-Secret-Token": env.TELEGRAM_WEBHOOK_SECRET,
        },
        body: JSON.stringify(update),
      }),
      env,
    );
    assert.equal(webhookResponse.status, 200);

    const job = [...d1.jobs.values()][0];
    assert.ok(job);

    const firstPullAuth = await signedBridgeRequest(env, "/bridge/pull", {});
    const firstPullResponse = await worker.fetch(firstPullAuth.request, env);
    assert.equal(firstPullResponse.status, 200);
    const firstPull = await firstPullResponse.json();
    assert.equal(firstPull.job.attempts, 1);

    const failedCompletionAuth = await signedBridgeRequest(env, "/bridge/complete", {
      job_id: job.job_id,
      lease_token: firstPull.job.lease_token,
      reply: "Do not replay an ambiguous response",
    });
    const failedCompletionResponse = await worker.fetch(failedCompletionAuth.request, env);
    assert.equal(failedCompletionResponse.status, 502);
    assert.deepEqual(await failedCompletionResponse.json(), {
      error: "telegram_delivery_quarantined",
      reason: "delivery_unknown",
    });
    assert.equal(job.state, "pending");
    assert.equal(job.quarantine_reason, "delivery_unknown");
    assert.ok(job.quarantined_at);
    assert.equal(job.lease_until, 0);
    assert.equal(job.lease_token_hash, null);
    assert.equal(telegramRequests.length, 1);

    const retryPullAuth = await signedBridgeRequest(env, "/bridge/pull", {});
    const retryPullResponse = await worker.fetch(retryPullAuth.request, env);
    assert.equal(retryPullResponse.status, 200);
    assert.deepEqual(await retryPullResponse.json(), { job: null });
    assert.equal(telegramRequests.length, 1, "an ambiguous Telegram send must never be replayed automatically");
  });
});

test("rejects stale timestamps and tampered HMAC signatures before consuming bridge nonces", async () => {
  const env = createEnv();
  const d1 = createMemoryD1();
  env.DB = d1.DB;
  env.BRIDGE_SHARED_SECRET = "bridge-shared-secret-for-tests-only-0123456789";
  env.QUEUE_ENCRYPTION_KEY = Buffer.alloc(32, 7).toString("base64url");

  const stale = await signedBridgeRequest(env, "/bridge/pull", {}, {
    timestamp: String(Math.floor(Date.now() / 1000) - 61),
    nonce: "nonce-stale-timestamp-00000001",
  });
  const staleResponse = await worker.fetch(stale.request, env);
  assert.equal(staleResponse.status, 401);
  assert.equal(d1.nonces.size, 0, "stale timestamps must be rejected before nonce storage");

  const valid = await signedBridgeRequest(env, "/bridge/pull", {}, {
    nonce: "nonce-tampered-signature-000001",
  });
  const tamperedHeaders = new Headers(valid.request.headers);
  tamperedHeaders.set("X-Bridge-Signature", "0".repeat(64));
  const tamperedRequest = new Request("https://edge.test/bridge/pull", {
    method: "POST",
    headers: tamperedHeaders,
    body: JSON.stringify({}),
  });
  const tamperedResponse = await worker.fetch(tamperedRequest, env);
  assert.equal(tamperedResponse.status, 401);
  assert.equal(d1.nonces.size, 0, "invalid signatures must be rejected before nonce storage");

  const legitimate = await signedBridgeRequest(env, "/bridge/pull", {}, {
    nonce: "nonce-legitimate-signature-00001",
  });
  const legitimateResponse = await worker.fetch(legitimate.request, env);
  assert.equal(legitimateResponse.status, 200);
  assert.deepEqual(await legitimateResponse.json(), { job: null });
  assert.equal(d1.nonces.size, 1, "only a valid, fresh signature may consume a nonce");
});



test("owner queue command reports only aggregate pending and quarantined counts", async () => {
  const env = createEnv();
  const d1 = createMemoryD1();
  env.DB = d1.DB;
  const telegramRequests = [];

  await withRuntimeMocks({
    fetchImpl: async (input, init) => {
      telegramRequests.push({ url: String(input), payload: JSON.parse(init.body) });
      return Response.json({ ok: true, result: { message_id: 78 } });
    },
    logImpl: () => {},
  }, async () => {
    const response = await worker.fetch(
      new Request("https://edge.test/telegram/webhook", {
        method: "POST",
        headers: {
          "content-type": "application/json",
          "X-Telegram-Bot-Api-Secret-Token": env.TELEGRAM_WEBHOOK_SECRET,
        },
        body: JSON.stringify({
          update_id: 52001,
          message: {
            from: { id: 123456789 },
            chat: { id: 123456789, type: "private" },
            text: "/queue",
          },
        }),
      }),
      env,
    );

    assert.equal(response.status, 200);
    assert.equal(d1.jobs.size, 0, "queue inspection must not enqueue another bridge job");
    assert.equal(telegramRequests.length, 1);
    assert.match(telegramRequests[0].payload.text, /در انتظار: 0/);
    assert.match(telegramRequests[0].payload.text, /قرنطینه: 0/);
    assert.doesNotMatch(telegramRequests[0].payload.text, /job_id|123456789/);
  });
});

test("expired sending jobs are quarantined instead of being replayed", async () => {
  const env = createEnv();
  const d1 = createMemoryD1();
  env.DB = d1.DB;
  env.BRIDGE_SHARED_SECRET = "bridge-shared-secret-for-tests-only-0123456789";
  env.QUEUE_ENCRYPTION_KEY = Buffer.alloc(32, 7).toString("base64url");

  const webhook = await worker.fetch(
    new Request("https://edge.test/telegram/webhook", {
      method: "POST",
      headers: {
        "content-type": "application/json",
        "X-Telegram-Bot-Api-Secret-Token": env.TELEGRAM_WEBHOOK_SECRET,
      },
      body: JSON.stringify({
        update_id: 52002,
        message: {
          from: { id: 123456789 },
          chat: { id: 123456789, type: "private" },
          text: "/status",
        },
      }),
    }),
    env,
  );
  assert.equal(webhook.status, 200);

  const job = [...d1.jobs.values()][0];
  const pull = await worker.fetch((await signedBridgeRequest(env, "/bridge/pull", {})).request, env);
  const pulled = await pull.json();
  assert.equal(pulled.job.attempts, 1);
  job.state = "sending";
  job.lease_until = 0;

  const nextPull = await worker.fetch((await signedBridgeRequest(env, "/bridge/pull", {})).request, env);
  assert.deepEqual(await nextPull.json(), { job: null });
  assert.equal(job.quarantine_reason, "delivery_unknown");
  assert.ok(job.quarantined_at);
  assert.equal(job.lease_token_hash, null);
});

test("bridge jobs stop after the bounded attempt budget", async () => {
  const env = createEnv();
  const d1 = createMemoryD1();
  env.DB = d1.DB;
  env.BRIDGE_SHARED_SECRET = "bridge-shared-secret-for-tests-only-0123456789";
  env.QUEUE_ENCRYPTION_KEY = Buffer.alloc(32, 7).toString("base64url");

  const webhook = await worker.fetch(
    new Request("https://edge.test/telegram/webhook", {
      method: "POST",
      headers: {
        "content-type": "application/json",
        "X-Telegram-Bot-Api-Secret-Token": env.TELEGRAM_WEBHOOK_SECRET,
      },
      body: JSON.stringify({
        update_id: 52003,
        message: {
          from: { id: 123456789 },
          chat: { id: 123456789, type: "private" },
          text: "/status",
        },
      }),
    }),
    env,
  );
  assert.equal(webhook.status, 200);

  const job = [...d1.jobs.values()][0];
  for (let attempt = 1; attempt <= 5; attempt += 1) {
    const pull = await worker.fetch((await signedBridgeRequest(env, "/bridge/pull", {})).request, env);
    const body = await pull.json();
    assert.equal(body.job.attempts, attempt);
    job.lease_until = 0;
  }

  const exhausted = await worker.fetch((await signedBridgeRequest(env, "/bridge/pull", {})).request, env);
  assert.deepEqual(await exhausted.json(), { job: null });
  assert.equal(job.attempts, 5);
  assert.equal(job.quarantine_reason, "attempt_limit_exceeded");
  assert.ok(job.quarantined_at);
});

test("ambiguous Telegram transport failures quarantine the delivery and cannot be replayed", async () => {
  const env = createEnv();
  const d1 = createMemoryD1();
  env.DB = d1.DB;
  env.BRIDGE_SHARED_SECRET = "bridge-shared-secret-for-tests-only-0123456789";
  env.QUEUE_ENCRYPTION_KEY = Buffer.alloc(32, 7).toString("base64url");

  await worker.fetch(
    new Request("https://edge.test/telegram/webhook", {
      method: "POST",
      headers: {
        "content-type": "application/json",
        "X-Telegram-Bot-Api-Secret-Token": env.TELEGRAM_WEBHOOK_SECRET,
      },
      body: JSON.stringify({
        update_id: 52004,
        message: {
          from: { id: 123456789 },
          chat: { id: 123456789, type: "private" },
          text: "/status",
        },
      }),
    }),
    env,
  );
  const job = [...d1.jobs.values()][0];
  const pull = await worker.fetch((await signedBridgeRequest(env, "/bridge/pull", {})).request, env);
  const pulled = await pull.json();

  const completion = await withRuntimeMocks({
    fetchImpl: async () => { throw new TypeError("network timeout"); },
    logImpl: () => {},
  }, async () => {
    const auth = await signedBridgeRequest(env, "/bridge/complete", {
      job_id: job.job_id,
      lease_token: pulled.job.lease_token,
      reply: "A possibly delivered reply",
    });
    return worker.fetch(auth.request, env);
  });
  assert.equal(completion.status, 502);
  assert.equal(job.quarantine_reason, "delivery_unknown");
  assert.ok(job.quarantined_at);

  const nextPull = await worker.fetch((await signedBridgeRequest(env, "/bridge/pull", {})).request, env);
  assert.deepEqual(await nextPull.json(), { job: null });
});

test("Telegram 429 uses bounded retry-after without discarding the job", async () => {
  const env = createEnv();
  const d1 = createMemoryD1();
  env.DB = d1.DB;
  env.BRIDGE_SHARED_SECRET = "bridge-shared-secret-for-tests-only-0123456789";
  env.QUEUE_ENCRYPTION_KEY = Buffer.alloc(32, 7).toString("base64url");

  await worker.fetch(
    new Request("https://edge.test/telegram/webhook", {
      method: "POST",
      headers: {
        "content-type": "application/json",
        "X-Telegram-Bot-Api-Secret-Token": env.TELEGRAM_WEBHOOK_SECRET,
      },
      body: JSON.stringify({
        update_id: 52005,
        message: {
          from: { id: 123456789 },
          chat: { id: 123456789, type: "private" },
          text: "/status",
        },
      }),
    }),
    env,
  );
  const job = [...d1.jobs.values()][0];
  const pull = await worker.fetch((await signedBridgeRequest(env, "/bridge/pull", {})).request, env);
  const pulled = await pull.json();

  const completion = await withRuntimeMocks({
    fetchImpl: async () => Response.json({
      ok: false,
      error_code: 429,
      parameters: { retry_after: 30 },
    }, { status: 429 }),
    logImpl: () => {},
  }, async () => {
    const auth = await signedBridgeRequest(env, "/bridge/complete", {
      job_id: job.job_id,
      lease_token: pulled.job.lease_token,
      reply: "Retry after Telegram rate limit",
    });
    return worker.fetch(auth.request, env);
  });
  assert.equal(completion.status, 503);
  assert.equal(job.state, "pending");
  assert.equal(job.quarantined_at, null);
  assert.ok(job.lease_until > Math.floor(Date.now() / 1000));

  const earlyPull = await worker.fetch((await signedBridgeRequest(env, "/bridge/pull", {})).request, env);
  assert.deepEqual(await earlyPull.json(), { job: null });

  job.lease_until = 0;
  const retryPull = await worker.fetch((await signedBridgeRequest(env, "/bridge/pull", {})).request, env);
  const retried = await retryPull.json();
  assert.equal(retried.job.attempts, 2);
});


test("native runtime requires Workers AI and the existing encryption secret for readiness", async () => {
  const env = createEnv();
  env.TELEGRAM_RUNTIME_MODE = "native";

  const notReady = await worker.fetch(new Request("https://edge.test/ready"), env);
  assert.equal(notReady.status, 503);
  assert.deepEqual(await notReady.json(), {
    status: "not_ready",
    service: "mr-siavash-el-ai-edge",
  });

  env.NATIVE_DB = {
    prepare(sql) {
      const requiredPrefixes = [
        "SELECT message_thread_id FROM native_conversation_messages",
        "SELECT message_thread_id FROM native_public_conversation_messages",
        "SELECT message_thread_id FROM native_tasks",
        "SELECT message_thread_id FROM native_memory_items",
        "SELECT message_thread_id FROM native_reminders",
        "SELECT confirmation_id FROM native_topic_delete_confirmations",
        "SELECT draft_id FROM native_generation_controls",
        "SELECT update_id FROM native_bot_invite_audit",
        "SELECT update_id, state, lease_until, processed_at FROM native_processed_updates",
        "SELECT widget_id, revision, pending_revision FROM native_shared_widgets",
        "SELECT target_key, viewer_scope, sync_status FROM native_widget_viewer_state",
        "SELECT chat_id, enabled, retention_days FROM native_group_intel_settings",
        "SELECT chat_id, participant_key, consent FROM native_group_intel_consents",
        "SELECT chat_id, source_key, target_key, interaction_count FROM native_group_intel_edges",
        "SELECT day_utc, category, event_count, updated_at FROM native_usage_daily_aggregates",
      ];
      if (requiredPrefixes.some(prefix => sql.startsWith(prefix))) {
        return { all: async () => ({ results: [] }) };
      }
      return env.DB.prepare(sql);
    },
  };
  env.AI = { run: async () => ({ response: "test" }) };
  env.QUEUE_ENCRYPTION_KEY = Buffer.alloc(32, 7).toString("base64url");
  const ready = await worker.fetch(new Request("https://edge.test/ready"), env);
  assert.equal(ready.status, 200);
  assert.deepEqual(await ready.json(), {
    status: "ready",
    service: "mr-siavash-el-ai-edge",
  });
});

test("native-only readiness and webhook idempotency use NATIVE_DB without the legacy DB binding", async () => {
  const env = createEnv();
  const d1 = createMemoryD1();
  delete env.DB;
  env.TELEGRAM_RUNTIME_MODE = "native";
  env.NATIVE_DB = d1.DB;
  env.AI = { run: async () => ({ response: "unused" }) };
  env.QUEUE_ENCRYPTION_KEY = Buffer.alloc(32, 7).toString("base64url");

  const ready = await worker.fetch(new Request("https://edge.test/ready"), env);
  assert.equal(ready.status, 200);

  const telegramRequests = [];
  await withRuntimeMocks({
    fetchImpl: async (input, init) => {
      telegramRequests.push({ url: String(input), payload: JSON.parse(init.body) });
      return Response.json({ ok: true, result: { message_id: 91 } });
    },
    logImpl: () => {},
  }, async () => {
    const update = {
      update_id: 54001,
      message: {
        from: { id: 123456789 },
        chat: { id: 123456789, type: "private" },
        text: "/status",
      },
    };
    const request = () => new Request("https://edge.test/telegram/webhook", {
      method: "POST",
      headers: {
        "content-type": "application/json",
        "X-Telegram-Bot-Api-Secret-Token": env.TELEGRAM_WEBHOOK_SECRET,
      },
      body: JSON.stringify(update),
    });

    const first = await worker.fetch(request(), env);
    assert.equal(first.status, 200);
    assert.deepEqual(await first.json(), { ok: true });

    const duplicate = await worker.fetch(request(), env);
    assert.equal(duplicate.status, 200);
    assert.deepEqual(await duplicate.json(), { ok: true, duplicate: true });
  });

  assert.equal(d1.processedUpdates.get(54001).state, "done");
  assert.equal(telegramRequests.length, 1, "duplicate native Telegram updates must not be replied to twice");
});

test("native scheduled webhook verification runs with NATIVE_DB and no legacy DB binding", async () => {
  const env = createEnv();
  delete env.DB;
  env.TELEGRAM_RUNTIME_MODE = "native";
  const queries = [];
  env.NATIVE_DB = {
    prepare(sql) {
      queries.push(sql.replace(/\\s+/g, " ").trim());
      return {
        bind() {
          return {
            run: async () => ({ meta: { changes: 0 } }),
            all: async () => ({ results: [] }),
          };
        },
        all: async () => ({ results: [] }),
      };
    },
  };
  const telegramRequests = [];
  const logs = [];

  await withRuntimeMocks({
    fetchImpl: async (input, init) => {
      const method = String(input).split("/").pop();
      telegramRequests.push({ method, payload: init?.body ? JSON.parse(init.body) : null });
      return Response.json({
        ok: true,
        result: {
          url: WEBHOOK_URL,
          allowed_updates: ["message", "inline_query", "callback_query", "widget_query", "shared_widget_query", "guest_message", "stopped_message_generation"],
        },
      });
    },
    logImpl: (...parts) => logs.push(parts.map(String).join(" ")),
  }, async () => {
    await worker.scheduled({ cron: "* * * * *" }, env);
  });

  assert.equal(queries.length > 0, true, "native scheduled processing must use NATIVE_DB");
  assert.deepEqual(telegramRequests.map(item => item.method), ["getWebhookInfo"]);
  assert.ok(logs.some(line => line.includes("telegram_webhook_already_registered")));
});

test("native runtime handles owner /start directly and does not enqueue a legacy bridge job", async () => {
  const env = createEnv();
  const d1 = createMemoryD1();
  env.DB = d1.DB;
  env.TELEGRAM_RUNTIME_MODE = "native";
  env.NATIVE_DB = d1.DB;
  env.AI = { run: async () => ({ response: "unused" }) };
  env.QUEUE_ENCRYPTION_KEY = Buffer.alloc(32, 7).toString("base64url");
  const telegramRequests = [];

  await withRuntimeMocks({
    fetchImpl: async (input, init) => {
      const url = String(input);
      const method = url.split("/").pop();
      const payload = JSON.parse(init.body);
      telegramRequests.push({ url, method, payload });
      if (method === "getWebhookInfo") {
        return Response.json({ ok: true, result: {
          url: env.TELEGRAM_WEBHOOK_URL,
          allowed_updates: ["message", "inline_query", "callback_query", "widget_query", "shared_widget_query", "stopped_message_generation"],
        } });
      }
      if (method === "setMySettings") return Response.json({ ok: true, result: true });
      if (method === "sendWidget") return Response.json({ ok: true, result: { message_id: 81 } });
      return Response.json({ ok: true, result: { message_id: 81 } });
    },
    logImpl: () => {},
  }, async () => {
    const response = await worker.fetch(
      new Request("https://edge.test/telegram/webhook", {
        method: "POST",
        headers: {
          "content-type": "application/json",
          "X-Telegram-Bot-Api-Secret-Token": env.TELEGRAM_WEBHOOK_SECRET,
        },
        body: JSON.stringify({
          update_id: 53001,
          message: {
            from: { id: 123456789 },
            chat: { id: 123456789, type: "private" },
            text: "/start",
          },
        }),
      }),
      env,
    );

    assert.equal(response.status, 200);
    assert.deepEqual(await response.json(), { ok: true });
    assert.equal(d1.processedUpdates.get(53001).state, "done");
    assert.equal(d1.jobs.size, 0);
    assert.deepEqual(telegramRequests.map(request => request.method), ["getWebhookInfo", "setMySettings", "sendWidget"]);
    assert.equal(telegramRequests[2].payload.chat_id, 123456789);
    assert.equal(telegramRequests[2].payload.allow_queries, true);
    assert.match(telegramRequests[2].payload.html, /MR_SIAVASH_EL_AI/);
  });
});


test("native runtime queues an owner-only Windows status command without touching the native chat path", async () => {
  const env = createEnv();
  const d1 = createMemoryD1();
  env.DB = d1.DB;
  env.NATIVE_DB = d1.DB;
  env.TELEGRAM_RUNTIME_MODE = "native";
  env.AI = { run: async () => ({ response: "unused" }) };
  env.QUEUE_ENCRYPTION_KEY = Buffer.alloc(32, 7).toString("base64url");
  env.BRIDGE_SHARED_SECRET = "B".repeat(43);
  const telegramRequests = [];

  await withRuntimeMocks({
    fetchImpl: async (input, init) => {
      telegramRequests.push({ url: String(input), payload: JSON.parse(init.body) });
      return Response.json({ ok: true, result: { message_id: 82 } });
    },
    logImpl: () => {},
  }, async () => {
    const response = await worker.fetch(new Request("https://edge.test/telegram/webhook", {
      method: "POST",
      headers: {
        "content-type": "application/json",
        "X-Telegram-Bot-Api-Secret-Token": env.TELEGRAM_WEBHOOK_SECRET,
      },
      body: JSON.stringify({
        update_id: 53002,
        message: {
          from: { id: 123456789 },
          chat: { id: 123456789, type: "private" },
          text: "/winstatus",
        },
      }),
    }), env);

    assert.equal(response.status, 200);
    assert.deepEqual(await response.json(), { ok: true });
    assert.equal(d1.processedUpdates.get(53002).state, "done");
    assert.equal(d1.jobs.size, 1);
    const [job] = [...d1.jobs.values()];
    assert.equal(job.update_id, 53002);
    assert.equal(job.chat_id, 123456789);
    assert.equal(job.telegram_user_id, 123456789);
    assert.equal(job.state, "pending");
    assert.equal(job.payload_ciphertext.includes("/winstatus"), false);
    assert.equal(telegramRequests.length, 1);
    assert.match(telegramRequests[0].payload.text, /صف امن ثبت شد/);
  });
});


test("native bridge queue rejects non-owner commands without changing cloud runtime", async () => {
  const env = createEnv();
  const d1 = createMemoryD1();
  env.DB = d1.DB;
  env.NATIVE_DB = d1.DB;
  env.TELEGRAM_RUNTIME_MODE = "native";
  env.AI = { run: async () => ({ response: "unused" }) };
  env.QUEUE_ENCRYPTION_KEY = Buffer.alloc(32, 7).toString("base64url");
  env.BRIDGE_SHARED_SECRET = "B".repeat(43);
  const telegramRequests = [];

  await withRuntimeMocks({
    fetchImpl: async (input, init) => {
      telegramRequests.push({ url: String(input), payload: JSON.parse(init.body) });
      return Response.json({ ok: true, result: { message_id: 83 } });
    },
    logImpl: () => {},
  }, async () => {
    const response = await worker.fetch(new Request("https://edge.test/telegram/webhook", {
      method: "POST",
      headers: {
        "content-type": "application/json",
        "X-Telegram-Bot-Api-Secret-Token": env.TELEGRAM_WEBHOOK_SECRET,
      },
      body: JSON.stringify({
        update_id: 53003,
        message: {
          from: { id: 987654321 },
          chat: { id: 987654321, type: "private" },
          text: "/winstatus",
        },
      }),
    }), env);

    assert.equal(response.status, 200);
    assert.equal(d1.jobs.size, 0);
    assert.equal(d1.processedUpdates.get(53003).state, "done");
    assert.equal(telegramRequests.length, 1);
    assert.match(telegramRequests[0].payload.text, /فقط برای مالک/);
  });
});


test("native runtime keeps /start available when the bridge secret is missing", async () => {
  const env = createEnv();
  const d1 = createMemoryD1();
  env.DB = d1.DB;
  env.NATIVE_DB = d1.DB;
  env.TELEGRAM_RUNTIME_MODE = "native";
  env.AI = { run: async () => ({ response: "unused" }) };
  env.QUEUE_ENCRYPTION_KEY = Buffer.alloc(32, 7).toString("base64url");
  env.BRIDGE_SHARED_SECRET = "";
  const telegramRequests = [];

  await withRuntimeMocks({
    fetchImpl: async (input, init) => {
      const url = String(input);
      const method = url.split("/").pop();
      const payload = JSON.parse(init.body);
      telegramRequests.push({ url, method, payload });
      if (method === "getWebhookInfo") {
        return Response.json({ ok: true, result: {
          url: env.TELEGRAM_WEBHOOK_URL,
          allowed_updates: ["message", "inline_query", "callback_query", "widget_query", "shared_widget_query", "stopped_message_generation"],
        } });
      }
      if (method === "setMySettings") return Response.json({ ok: true, result: true });
      if (method === "sendWidget") return Response.json({ ok: true, result: { message_id: 84 } });
      return Response.json({ ok: true, result: { message_id: 84 } });
    },
    logImpl: () => {},
  }, async () => {
    const response = await worker.fetch(new Request("https://edge.test/telegram/webhook", {
      method: "POST",
      headers: {
        "content-type": "application/json",
        "X-Telegram-Bot-Api-Secret-Token": env.TELEGRAM_WEBHOOK_SECRET,
      },
      body: JSON.stringify({
        update_id: 53004,
        message: {
          from: { id: 123456789 },
          chat: { id: 123456789, type: "private" },
          text: "/start",
        },
      }),
    }), env);

    assert.equal(response.status, 200);
    assert.equal(d1.jobs.size, 0);
    assert.equal(d1.processedUpdates.get(53004).state, "done");
    assert.deepEqual(telegramRequests.map(request => request.method), ["getWebhookInfo", "setMySettings", "sendWidget"]);
    assert.equal(telegramRequests[2].payload.chat_id, 123456789);
    assert.equal(telegramRequests[2].payload.allow_queries, true);
    assert.match(telegramRequests[2].payload.html, /MR_SIAVASH_EL_AI/);
  });
});


test("native /pair CODE enters the encrypted queue while /start stays on the native path", async () => {
  const env = createEnv();
  const d1 = createMemoryD1();
  env.DB = d1.DB;
  env.NATIVE_DB = d1.DB;
  env.TELEGRAM_RUNTIME_MODE = "native";
  env.AI = { run: async () => ({ response: "unused" }) };
  env.QUEUE_ENCRYPTION_KEY = Buffer.alloc(32, 7).toString("base64url");
  env.BRIDGE_SHARED_SECRET = "B".repeat(43);
  const telegramRequests = [];

  await withRuntimeMocks({
    fetchImpl: async (input, init) => {
      telegramRequests.push({ url: String(input), payload: JSON.parse(init.body) });
      return Response.json({ ok: true, result: { message_id: 85 } });
    },
    logImpl: () => {},
  }, async () => {
    const response = await worker.fetch(new Request("https://edge.test/telegram/webhook", {
      method: "POST",
      headers: {
        "content-type": "application/json",
        "X-Telegram-Bot-Api-Secret-Token": env.TELEGRAM_WEBHOOK_SECRET,
      },
      body: JSON.stringify({
        update_id: 53005,
        message: {
          from: { id: 123456789 },
          chat: { id: 123456789, type: "private" },
          text: "/pair " + "P".repeat(32),
        },
      }),
    }), env);

    assert.equal(response.status, 200);
    assert.equal(d1.jobs.size, 1);
    assert.equal([...d1.jobs.values()][0].payload_ciphertext.includes("P".repeat(32)), false);
    assert.equal(telegramRequests.length, 1);
    assert.match(telegramRequests[0].payload.text, /صف امن ثبت شد/);
  });
});


test("native /queue reports bridge counters without claiming the local consumer is online", async () => {
  const env = createEnv();
  const d1 = createMemoryD1();
  env.DB = d1.DB;
  env.NATIVE_DB = d1.DB;
  env.TELEGRAM_RUNTIME_MODE = "native";
  env.AI = { run: async () => ({ response: "unused" }) };
  env.QUEUE_ENCRYPTION_KEY = Buffer.alloc(32, 7).toString("base64url");
  const telegramRequests = [];

  await withRuntimeMocks({
    fetchImpl: async (input, init) => {
      telegramRequests.push({ url: String(input), payload: JSON.parse(init.body) });
      return Response.json({ ok: true, result: { message_id: 86 } });
    },
    logImpl: () => {},
  }, async () => {
    const response = await worker.fetch(new Request("https://edge.test/telegram/webhook", {
      method: "POST",
      headers: {
        "content-type": "application/json",
        "X-Telegram-Bot-Api-Secret-Token": env.TELEGRAM_WEBHOOK_SECRET,
      },
      body: JSON.stringify({
        update_id: 53006,
        message: {
          from: { id: 123456789 },
          chat: { id: 123456789, type: "private" },
          text: "/queue",
        },
      }),
    }), env);

    assert.equal(response.status, 200);
    assert.equal(d1.jobs.size, 0);
    assert.match(telegramRequests[0].payload.text, /وضعیت صف اتصال محلی/);
    assert.match(telegramRequests[0].payload.text, /نشان می‌دهد، نه آنلاین‌بودن رایانه/);
  });
});


test("minute reminder tick also verifies and repairs the Telegram webhook", async () => {
  const env = createEnv();
  const telegramRequests = [];
  const logs = [];

  await withRuntimeMocks({
    fetchImpl: async (input, init) => {
      const url = String(input);
      const method = url.split("/").pop();
      telegramRequests.push({ url, method, init });
      return Response.json({
        ok: true,
        result: {
          url: WEBHOOK_URL,
          allowed_updates: ["message", "inline_query", "callback_query", "widget_query", "shared_widget_query", "guest_message", "stopped_message_generation"],
        },
      });
    },
    logImpl: (...parts) => logs.push(parts.map(String).join(" ")),
  }, async () => {
    await worker.scheduled({ cron: "* * * * *" }, env);
  });

  assert.deepEqual(
    telegramRequests.map(request => request.method),
    ["getWebhookInfo"],
    "the known-good webhook must be checked on the active minute trigger",
  );
  assert.ok(logs.some(line => line.includes("telegram_webhook_already_registered")));
});


test("minute reminder tick repairs a webhook missing callback_query updates", async () => {
  const env = createEnv();
  const telegramRequests = [];
  const logs = [];
  let webhookRead = 0;

  await withRuntimeMocks({
    fetchImpl: async (input, init) => {
      const url = String(input);
      const method = url.split("/").pop();
      const payload = init?.body ? JSON.parse(init.body) : null;
      telegramRequests.push({ url, method, payload });
      if (method === "setWebhook") {
        return Response.json({ ok: true, result: true });
      }
      webhookRead += 1;
      return Response.json({
        ok: true,
        result: {
          url: WEBHOOK_URL,
          allowed_updates: webhookRead === 1
            ? ["message", "inline_query"]
            : ["message", "inline_query", "callback_query", "widget_query", "shared_widget_query", "stopped_message_generation"],
        },
      });
    },
    logImpl: (...parts) => logs.push(parts.map(String).join(" ")),
  }, async () => {
    await worker.scheduled({ cron: "* * * * *" }, env);
  });

  assert.deepEqual(
    telegramRequests.map(request => request.method),
    ["getWebhookInfo", "setWebhook", "getWebhookInfo"],
  );
  const registration = telegramRequests.find(request => request.method === "setWebhook");
  assert.deepEqual(registration.payload.allowed_updates, ["message", "inline_query", "callback_query", "widget_query", "shared_widget_query", "guest_message", "stopped_message_generation"]);
  assert.ok(logs.some(line => line.includes("telegram_webhook_auto_registered")));
});

test("webhook transport diagnostics safely report outer error names and token format only", async () => {
  const env = createEnv();
  const logs = [];

  await withRuntimeMocks({
    fetchImpl: async () => {
      throw new TypeError("do not persist this potentially sensitive detail");
    },
    logImpl: (...parts) => logs.push(parts.map(String).join(" ")),
  }, async () => {
    const response = await worker.fetch(registrationRequest(env), env);
    assert.equal(response.status, 502);
  });

  const line = logs.find(value => value.includes("webhook_registration_failed"));
  assert.ok(line);
  const diagnostic = JSON.parse(line);
  assert.equal(diagnostic.network_error_name, "TypeError");
  assert.equal(diagnostic.network_error_code, null);
  assert.equal(diagnostic.telegram_bot_token_format_valid, true);
  assert.equal(line.includes(env.TELEGRAM_BOT_TOKEN), false);
  assert.equal(line.includes("do not persist this potentially sensitive detail"), false);
});

test("webhook transport diagnostics mark malformed token shape without exposing it", async () => {
  const env = createEnv();
  env.TELEGRAM_BOT_TOKEN = "not-a-valid-bot-token";
  const logs = [];

  await withRuntimeMocks({
    fetchImpl: async () => {
      throw new TypeError("fetch failed");
    },
    logImpl: (...parts) => logs.push(parts.map(String).join(" ")),
  }, async () => {
    const response = await worker.fetch(registrationRequest(env), env);
    assert.equal(response.status, 502);
  });

  const line = logs.find(value => value.includes("webhook_registration_failed"));
  assert.ok(line);
  const diagnostic = JSON.parse(line);
  assert.equal(diagnostic.telegram_bot_token_format_valid, false);
  assert.equal(line.includes(env.TELEGRAM_BOT_TOKEN), false);
});




















test("Bot API requests use redirect=manual and reject redirects without following them", async () => {
  const env = createEnv();
  const logs = [];
  const calls = [];
  const actualUrl = `https://api.telegram.org/bot${env.TELEGRAM_BOT_TOKEN}/getWebhookInfo`;

  await withRuntimeMocks({
    fetchImpl: async (input, init) => {
      const url = String(input);
      calls.push({ url, redirect: init?.redirect, method: init?.method });
      assert.equal(url, actualUrl);
      return new Response(null, {
        status: 302,
        headers: { location: "https://core.telegram.org/bots/api?must-not-be-followed" },
      });
    },
    logImpl: (...parts) => logs.push(parts.map(String).join(" ")),
  }, async () => {
    await worker.scheduled({ cron: "* * * * *" }, env);
  });

  assert.equal(calls.length, 1);
  assert.equal(calls[0].redirect, "manual");
  const line = logs.find(value => value.includes("telegram_webhook_auto_registration_failed"));
  assert.ok(line);
  const diagnostic = JSON.parse(line);
  assert.equal(diagnostic.kind, "redirect_rejected");
  assert.equal(diagnostic.http_status, 302);
  assert.equal(line.includes(env.TELEGRAM_BOT_TOKEN), false);
  assert.equal(line.includes("must-not-be-followed"), false);
});

test("Bot API accepts a successful HTTP response in manual redirect mode", async () => {
  const env = createEnv();
  const logs = [];
  const calls = [];
  const actualUrl = `https://api.telegram.org/bot${env.TELEGRAM_BOT_TOKEN}/getWebhookInfo`;

  await withRuntimeMocks({
    fetchImpl: async (input, init) => {
      const url = String(input);
      calls.push({ url, redirect: init?.redirect, method: init?.method });
      assert.equal(url, actualUrl);
      return Response.json({
        ok: true,
        result: { url: WEBHOOK_URL, pending_update_count: 0, allowed_updates: ["message", "inline_query", "callback_query", "widget_query", "shared_widget_query", "guest_message", "stopped_message_generation"] },
      }, { status: 200 });
    },
    logImpl: (...parts) => logs.push(parts.map(String).join(" ")),
  }, async () => {
    await worker.scheduled({ cron: "* * * * *" }, env);
  });

  assert.equal(calls.length, 1);
  assert.equal(calls[0].redirect, "manual");
  assert.ok(logs.some(line => line.includes("telegram_webhook_already_registered")));
});



test("webhook routes stopped_message_generation to the matching native D1 control", async () => {
  const env = createEnv();
  const d1 = createMemoryD1();
  env.DB = d1.DB;
  env.NATIVE_DB = d1.DB;
  env.TELEGRAM_RUNTIME_MODE = "native";
  env.AI = { run: async () => ({ response: "unused" }) };
  env.QUEUE_ENCRYPTION_KEY = Buffer.alloc(32, 7).toString("base64url");
  const draftId = 7001;
  const control = {
    owner_scope: "owner",
    chat_id: 123456789,
    message_thread_id: 202,
    draft_id: draftId,
    state: "running",
    expires_at: Math.floor(Date.now() / 1000) + 300,
    created_at: Math.floor(Date.now() / 1000),
    updated_at: Math.floor(Date.now() / 1000),
  };
  d1.generationControls.set("owner:123456789:202:" + draftId, control);

  const update = {
    update_id: 60001,
    stopped_message_generation: {
      chat: { id: 123456789, type: "private" },
      message_thread_id: 202,
      draft_id: draftId,
    },
  };
  const logs = [];
  const originalFetch = globalThis.fetch;
  let response;
  await withRuntimeMocks({
    fetchImpl: (...args) => originalFetch(...args),
    logImpl: (...parts) => logs.push(parts.map(String).join(" ")),
  }, async () => {
    response = await worker.fetch(new Request("https://edge.test/telegram/webhook", {
      method: "POST",
      headers: {
        "content-type": "application/json",
        "X-Telegram-Bot-Api-Secret-Token": env.TELEGRAM_WEBHOOK_SECRET,
      },
      body: JSON.stringify(update),
    }), env);
  });

  const responseBody = await response.text();
  assert.equal(response.status, 200, responseBody + "\\n" + logs.join("\\n"));
  assert.deepEqual(JSON.parse(responseBody), { ok: true });
  assert.equal(control.state, "stopped");
  assert.equal(d1.processedUpdates.get(60001).state, "done");
});

test("webhook dispatches inline queries to the native inline answer path", async () => {
  const env = createEnv();
  const d1 = createMemoryD1();
  env.DB = d1.DB;
  const requests = [];
  const update = {
    update_id: 59001,
    inline_query: {
      id: "inline-webhook-59001",
      from: { id: 987654321 },
      query: "سلام از وبهوک",
      offset: "",
      chat_type: "group",
    },
  };

  await withRuntimeMocks({
    fetchImpl: async (input, init) => {
      const url = String(input);
      requests.push({ url, body: JSON.parse(init.body) });
      if (url.endsWith("/answerInlineQuery")) {
        return Response.json({ ok: true, result: true });
      }
      throw new Error("unexpected Telegram API method");
    },
    logImpl: () => {},
  }, async () => {
    const response = await worker.fetch(
      new Request("https://edge.test/telegram/webhook", {
        method: "POST",
        headers: {
          "content-type": "application/json",
          "X-Telegram-Bot-Api-Secret-Token": env.TELEGRAM_WEBHOOK_SECRET,
        },
        body: JSON.stringify(update),
      }),
      env,
    );
    assert.equal(response.status, 200);
    assert.deepEqual(await response.json(), { ok: true });
  });

  assert.equal(requests.length, 1);
  assert.ok(requests[0].url.endsWith("/answerInlineQuery"));
  assert.equal(requests[0].body.inline_query_id, "inline-webhook-59001");
  assert.equal(requests[0].body.cache_time, 0);
  assert.equal(requests[0].body.is_personal, true);
  assert.equal(
    requests[0].body.results[0].input_message_content.message_text,
    "سلام از وبهوک",
  );
});


test("serves the Telegram Mini App and authenticates initData on the Worker", async () => {
  const env = createEnv();
  const now = Math.floor(Date.now() / 1000);
  const fields = new Map([
    ["auth_date", String(now)],
    ["query_id", "worker-miniapp-query"],
    ["user", JSON.stringify({
      id: 123456789,
      first_name: "Siavash",
      last_name: "Owner",
      username: "MR_SIAVASH_IR_BOT",
      language_code: "fa",
    })],
  ]);
  const checkString = Array.from(fields.entries())
    .sort(([left], [right]) => left < right ? -1 : left > right ? 1 : 0)
    .map(([key, value]) => key + "=" + value)
    .join("\n");
  const secretKey = await crypto.subtle.importKey(
    "raw",
    new TextEncoder().encode("WebAppData"),
    { name: "HMAC", hash: "SHA-256" },
    false,
    ["sign"],
  );
  const secret = await crypto.subtle.sign(
    "HMAC",
    secretKey,
    new TextEncoder().encode(env.TELEGRAM_BOT_TOKEN),
  );
  const dataKey = await crypto.subtle.importKey(
    "raw",
    secret,
    { name: "HMAC", hash: "SHA-256" },
    false,
    ["sign"],
  );
  const hashBytes = new Uint8Array(await crypto.subtle.sign(
    "HMAC",
    dataKey,
    new TextEncoder().encode(checkString),
  ));
  const hash = Array.from(hashBytes, value => value.toString(16).padStart(2, "0")).join("");
  const params = new URLSearchParams();
  for (const [key, value] of fields.entries()) params.set(key, value);
  params.set("hash", hash);

  const page = await worker.fetch(new Request("https://edge.test/miniapp"), env);
  assert.equal(page.status, 200);
  assert.match(page.headers.get("content-type"), /text\/html/);
  assert.match(page.headers.get("content-security-policy"), /https:\/\/telegram\.org/);
  const html = await page.text();
  assert.match(html, /MR_SIAVASH_EL_AI/);
  assert.match(html, /X-Telegram-Init-Data/);
  assert.doesNotMatch(html, /initDataUnsafe/);

  const session = await worker.fetch(new Request("https://edge.test/miniapp/session", {
    method: "POST",
    headers: {
      "Origin": "https://edge.test",
      "Content-Type": "application/json",
      "X-Telegram-Init-Data": params.toString(),
    },
    body: "{}",
  }), env);
  assert.equal(session.status, 200);
  assert.deepEqual(await session.json(), {
    ok: true,
    auth_date: now,
    user: {
      id: 123456789,
      firstName: "Siavash",
      lastName: "Owner",
      username: "MR_SIAVASH_IR_BOT",
      languageCode: "fa",
      isPremium: false,
    },
    role: "owner",
  });
});

test("Mini App session endpoint rejects absent initData, stale browser origins and wrong methods", async () => {
  const env = createEnv();
  const missing = await worker.fetch(new Request("https://edge.test/miniapp/session", {
    method: "POST",
    headers: { "Origin": "https://edge.test" },
    body: "{}",
  }), env);
  assert.equal(missing.status, 401);

  const crossOrigin = await worker.fetch(new Request("https://edge.test/miniapp/session", {
    method: "POST",
    headers: { "Origin": "https://attacker.example", "X-Telegram-Init-Data": "anything" },
    body: "{}",
  }), env);
  assert.equal(crossOrigin.status, 403);

  const wrongMethod = await worker.fetch(new Request("https://edge.test/miniapp/session"), env);
  assert.equal(wrongMethod.status, 405);
});
