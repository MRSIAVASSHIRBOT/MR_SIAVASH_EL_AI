import assert from "node:assert/strict";
import test from "node:test";

import {
  createHubNativeTodo,
  getHubNativeStatus,
  pairHubNativeClient,
  validateHubApiBaseUrl,
} from "../src/hub_native.js";

const OWNER_ID = 123456789;
const CLIENT_ID = "6f7853ee-5c0e-41c6-9aa4-a1b7b2c65e24";
const KEY = Buffer.alloc(32, 11).toString("base64url");
const ACCESS = "A".repeat(48);
const REFRESH = "R".repeat(64);
const ACCESS_NEXT = "B".repeat(48);
const REFRESH_NEXT = "S".repeat(64);
const SCOPES = ["status:read", "tasks:create", "tasks:read"];

class CredentialD1 {
  constructor() {
    this.row = null;
  }

  prepare(sql) {
    const db = this;
    return {
      values: [],
      bind(...values) {
        this.values = values;
        return this;
      },
      async first() {
        if (sql.includes("SELECT ciphertext, generation FROM native_hub_credentials")) {
          return db.row ? { ...db.row } : null;
        }
        throw new Error("unexpected first SQL: " + sql);
      },
      async run() {
        if (sql.includes("INSERT INTO native_hub_credentials")) {
          if (db.row) return { meta: { changes: 0 } };
          const [, ciphertext, updated_at] = this.values;
          db.row = { credential_id: "owner", ciphertext, generation: 1, updated_at };
          return { meta: { changes: 1 } };
        }
        if (sql.includes("UPDATE native_hub_credentials SET ciphertext")) {
          const [ciphertext, updated_at, credential_id, generation] = this.values;
          if (!db.row || db.row.credential_id !== credential_id || db.row.generation !== generation) {
            return { meta: { changes: 0 } };
          }
          db.row = { ...db.row, ciphertext, generation: db.row.generation + 1, updated_at };
          return { meta: { changes: 1 } };
        }
        if (sql.includes("DELETE FROM native_hub_credentials")) {
          const existed = Boolean(db.row);
          db.row = null;
          return { meta: { changes: existed ? 1 : 0 } };
        }
        throw new Error("unexpected run SQL: " + sql);
      },
    };
  }
}

function environment(db = new CredentialD1(), scopes = SCOPES) {
  return {
    ALLOWED_TELEGRAM_USER_ID: String(OWNER_ID),
    HUB_API_BASE_URL: "https://hub.example.test",
    HUB_NATIVE_CLIENT_ID: CLIENT_ID,
    NATIVE_DB: db,
    QUEUE_ENCRYPTION_KEY: KEY,
    scopes,
  };
}

function jsonResponse(payload, status = 200) {
  return new Response(JSON.stringify(payload), {
    status,
    headers: { "content-type": "application/json" },
  });
}

function tokenResponse({ access = ACCESS, refresh = REFRESH, expires = 900 } = {}) {
  return {
    access_token: access,
    token_type: "bearer",
    expires_in: expires,
    refresh_token: refresh,
    refresh_expires_in: 30 * 24 * 60 * 60,
    client_id: CLIENT_ID,
    scopes: SCOPES,
  };
}

test("remote HUB base URLs must use HTTPS and cannot embed credentials or path segments", () => {
  assert.equal(validateHubApiBaseUrl("https://hub.example.test"), "https://hub.example.test");
  assert.equal(validateHubApiBaseUrl("http://127.0.0.1:8000"), "http://127.0.0.1:8000");
  assert.throws(() => validateHubApiBaseUrl("http://hub.example.test"), /hub_api_url_invalid/);
  assert.throws(() => validateHubApiBaseUrl("https://user:pass@hub.example.test"), /hub_api_url_invalid/);
  assert.throws(() => validateHubApiBaseUrl("https://hub.example.test/private"), /hub_api_url_invalid/);
});

test("pairing stores only an encrypted credential envelope and status uses the paired token", async () => {
  const db = new CredentialD1();
  const env = environment(db);
  const calls = [];
  const fetchImpl = async (url, init) => {
    const path = new URL(url).pathname;
    calls.push({ path, init });
    if (path.endsWith("/exchange")) return jsonResponse(tokenResponse());
    if (path.endsWith("/status")) {
      assert.equal(init.headers.Authorization, "Bearer " + ACCESS);
      assert.equal(init.headers["X-Telegram-User-Id"], String(OWNER_ID));
      return jsonResponse({ status: "authenticated", client_id: CLIENT_ID, label: "EL_AI Native", scopes: SCOPES });
    }
    throw new Error("unexpected HUB route " + path);
  };

  const paired = await pairHubNativeClient(env, "P".repeat(48), { fetchImpl });
  assert.equal(paired.paired, true);
  assert.equal(paired.client_id, CLIENT_ID);
  assert.equal(db.row.generation, 1);
  assert.equal(db.row.ciphertext.includes(ACCESS), false);
  assert.equal(db.row.ciphertext.includes(REFRESH), false);

  const status = await getHubNativeStatus(env, OWNER_ID, { fetchImpl });
  assert.equal(status.status, "authenticated");
  assert.deepEqual(status.scopes, [...SCOPES].sort());
  assert.deepEqual(calls.map((item) => item.path), [
    "/integrations/telegram/exchange",
    "/integrations/telegram/status",
  ]);
});

test("expired access token is refreshed with rotation before a HUB request", async () => {
  const db = new CredentialD1();
  const env = environment(db);
  const calls = [];
  const fetchImpl = async (url, init) => {
    const path = new URL(url).pathname;
    calls.push({ path, init });
    if (path.endsWith("/exchange")) return jsonResponse(tokenResponse({ expires: 30 }));
    if (path.endsWith("/refresh")) {
      const body = JSON.parse(init.body);
      assert.equal(body.refresh_token, REFRESH);
      return jsonResponse(tokenResponse({ access: ACCESS_NEXT, refresh: REFRESH_NEXT }));
    }
    if (path.endsWith("/status")) {
      assert.equal(init.headers.Authorization, "Bearer " + ACCESS_NEXT);
      return jsonResponse({ status: "authenticated", client_id: CLIENT_ID, label: "EL_AI", scopes: SCOPES });
    }
    throw new Error("unexpected HUB route " + path);
  };

  await pairHubNativeClient(env, "P".repeat(48), { fetchImpl });
  await getHubNativeStatus(env, OWNER_ID, { fetchImpl, now: () => Date.now() });
  assert.deepEqual(calls.map((item) => item.path), [
    "/integrations/telegram/exchange",
    "/integrations/telegram/refresh",
    "/integrations/telegram/status",
  ]);
  assert.equal(db.row.generation, 2);
  assert.equal(db.row.ciphertext.includes(REFRESH_NEXT), false);
});

test("missing scope fails closed before making a HUB request", async () => {
  const db = new CredentialD1();
  const env = environment(db, ["status:read"]);
  const fetchImpl = async (url) => {
    if (new URL(url).pathname.endsWith("/exchange")) {
      return jsonResponse({ ...tokenResponse(), scopes: ["status:read"] });
    }
    throw new Error("no authenticated request should be made");
  };
  await pairHubNativeClient(env, "P".repeat(48), { fetchImpl });
  await assert.rejects(
    createHubNativeTodo(env, OWNER_ID, "تمرین ریاضی", 101, { fetchImpl }),
    (error) => error?.code === "hub_scope_denied",
  );
});

test("owner identity is enforced before network calls", async () => {
  const env = environment();
  let called = false;
  await assert.rejects(
    getHubNativeStatus(env, OWNER_ID + 1, { fetchImpl: async () => { called = true; } }),
    (error) => error?.code === "hub_owner_required",
  );
  assert.equal(called, false);
});
