import assert from "node:assert/strict";
import test from "node:test";
import { Script } from "node:vm";
import { createHmac } from "node:crypto";

import worker from "../src/index.js";
import { buildMiniAppPage } from "../src/mini_app.js";
import { decryptConversationPayload } from "../src/native.js";

const OWNER_ID = 123456789;
const BOT_TOKEN = "123456789:" + "B".repeat(35);
const KEY = Buffer.alloc(32, 7).toString("base64url");

function initData(userId = OWNER_ID) {
  const values = new URLSearchParams();
  values.set("auth_date", String(Math.floor(Date.now() / 1000)));
  values.set("query_id", "AAEAAExampleQuery");
  values.set("user", JSON.stringify({ id: userId, first_name: "Test" }));
  const dataCheckString = [...values.entries()]
    .sort(([left], [right]) => left < right ? -1 : left > right ? 1 : 0)
    .map(([key, value]) => key + "=" + value)
    .join("\n");
  const secret = createHmac("sha256", "WebAppData").update(BOT_TOKEN).digest();
  values.set("hash", createHmac("sha256", secret).update(dataCheckString).digest("hex"));
  return values.toString();
}

class MiniAppD1 {
  constructor() { this.tasks = []; this.memories = []; this.reminders = []; }
  prepare(sql) {
    const db = this;
    return {
      values: [],
      bind(...values) { this.values = values; return this; },
      async all() {
        if (sql.includes("FROM native_tasks")) return { results: db.tasks.filter(row => row.owner_scope === "owner" && row.status === "open").slice(0, 20) };
        if (sql.includes("FROM native_memory_items")) return { results: db.memories.filter(row => row.owner_scope === "owner").slice(0, 20) };
        if (sql.includes("FROM native_reminders")) return { results: db.reminders.filter(row => row.owner_scope === "owner" && row.status === "pending").slice(0, 20) };
        throw new Error("unexpected all query: " + sql);
      },
      async run() {
        if (sql.includes("INSERT INTO native_tasks")) {
          const [task_id, owner_scope, title_ciphertext, created_at, updated_at] = this.values;
          db.tasks.push({ task_id, owner_scope, title_ciphertext, status: "open", created_at, updated_at });
          return { meta: { changes: 1 } };
        }
        if (sql.includes("UPDATE native_tasks SET status = 'done'")) {
          const [updated_at, task_id, scope] = this.values;
          const row = db.tasks.find(item => item.task_id === task_id && item.owner_scope === scope && item.status === "open");
          if (row) { row.status = "done"; row.updated_at = updated_at; }
          return { meta: { changes: row ? 1 : 0 } };
        }
        if (sql.includes("INSERT INTO native_memory_items")) {
          const [memory_id, owner_scope, content_ciphertext, created_at] = this.values;
          db.memories.push({ memory_id, owner_scope, content_ciphertext, created_at });
          return { meta: { changes: 1 } };
        }
        if (sql.includes("DELETE FROM native_memory_items")) {
          const [memory_id, scope] = this.values;
          const before = db.memories.length;
          db.memories = db.memories.filter(item => !(item.memory_id === memory_id && item.owner_scope === scope));
          return { meta: { changes: before - db.memories.length } };
        }
        if (sql.includes("INSERT INTO native_reminders")) {
          const [reminder_id, owner_scope, payload_ciphertext, due_at, created_at, updated_at] = this.values;
          db.reminders.push({ reminder_id, owner_scope, payload_ciphertext, due_at, status: "pending", created_at, updated_at });
          return { meta: { changes: 1 } };
        }
        if (sql.includes("UPDATE native_reminders SET status = 'cancelled'")) {
          const [updated_at, reminder_id, scope] = this.values;
          const row = db.reminders.find(item => item.reminder_id === reminder_id && item.owner_scope === scope && item.status === "pending");
          if (row) { row.status = "cancelled"; row.updated_at = updated_at; }
          return { meta: { changes: row ? 1 : 0 } };
        }
        throw new Error("unexpected run query: " + sql);
      },
    };
  }
}

function createEnv() {
  const DB = {
    lastSeenAt: null,
    hubStatus: null,
    prepare(sql) {
      return {
        async first() {
          if (sql.includes("FROM bridge_runtime_status")) {
            return DB.lastSeenAt === null ? null : { last_seen_at: DB.lastSeenAt };
          }
          if (sql.includes("FROM bridge_hub_status")) {
            return DB.hubStatus;
          }
          throw new Error("unexpected bridge status query: " + sql);
        },
      };
    },
  };
  return {
    TELEGRAM_BOT_TOKEN: BOT_TOKEN,
    ALLOWED_TELEGRAM_USER_ID: String(OWNER_ID),
    QUEUE_ENCRYPTION_KEY: KEY,
    NATIVE_DB: new MiniAppD1(),
    DB,
  };
}

async function call(env, path, method = "GET", payload, signed = initData()) {
  const headers = { "X-Telegram-Init-Data": signed };
  if (payload !== undefined) headers["content-type"] = "application/json";
  return worker.fetch(new Request("https://example.test" + path, {
    method, headers, body: payload === undefined ? undefined : JSON.stringify(payload),
  }), env);
}

test("serves the Mini App with Telegram-only framing and no-store headers", async () => {
  const response = await worker.fetch(new Request("https://example.test/app"), createEnv());
  const html = await response.text();
  assert.equal(response.status, 200);
  assert.match(html, /MR_SIAVASH_EL_AI/);
  assert.match(html, /telegram-web-app\.js/);
  assert.match(html, /فرمان‌های ربات/);
  assert.match(html, /command-search/);
  assert.match(response.headers.get("content-security-policy"), /frame-ancestors https:\/\/web\.telegram\.org/);
  assert.equal(response.headers.get("cache-control"), "no-store");
});

test("generated Mini App inline JavaScript parses after template escaping", async () => {
  const response = buildMiniAppPage();
  const html = await response.text();
  const match = html.match(/<script>\s*([\s\S]*?)<\/script>/);
  assert.ok(match, "expected the inline Mini App script");
  assert.doesNotThrow(() => new Script(match[1]));
});

test("blocks requests without valid Telegram owner initData", async () => {
  const env = createEnv();
  const response = await call(env, "/mini-app/api/dashboard", "GET", undefined, "");
  assert.equal(response.status, 401);
  const otherOwner = await call(env, "/mini-app/api/dashboard", "GET", undefined, initData(OWNER_ID + 1));
  assert.equal(otherOwner.status, 401);
});

test("returns the current command catalogue only to the authenticated owner", async () => {
  const env = createEnv();
  const response = await call(env, "/mini-app/api/commands");
  const body = await response.json();
  assert.equal(response.status, 200);
  assert.equal(body.publicCommands.length, 9);
  assert.equal(body.ownerCommands.length, 55);
  for (const command of ["devices", "deviceopen", "devicestatus"]) {
    assert.ok(body.ownerCommands.some(item => item.command === command));
  }
  for (const command of ["bizread", "bizsuggest", "bizsummarize", "biztranslate", "bizsticker"]) {
    assert.ok(body.ownerCommands.some(item => item.command === command));
  }
  assert.ok(body.publicCommands.some(item => item.command === "help"));
  assert.ok(body.ownerCommands.some(item => item.command === "calc"));
  assert.ok(body.ownerCommands.some(item => item.command === "bizname"));
  const denied = await call(env, "/mini-app/api/commands", "GET", undefined, initData(OWNER_ID + 1));
  assert.equal(denied.status, 401);
});

test("reports Local Bridge liveness without claiming HUB pairing", async () => {
  const env = createEnv();
  let response = await call(env, "/mini-app/api/connection");
  assert.equal(response.status, 200);
  let body = await response.json();
  assert.equal(body.local_bridge.online, false);
  assert.equal(body.local_bridge.last_seen_at, null);
  assert.equal(body.hub_pairing.status, "unknown");
  assert.deepEqual(body.hub_pairing.scopes, []);

  env.DB.lastSeenAt = Math.floor(Date.now() / 1000) - 5;
  env.DB.hubStatus = {
    status: "authenticated",
    scopes_json: JSON.stringify(["status:read", "tasks:read"]),
    checked_at: Math.floor(Date.now() / 1000) - 3,
  };
  response = await call(env, "/mini-app/api/connection");
  body = await response.json();
  assert.equal(body.local_bridge.online, true);
  assert.ok(body.local_bridge.age_seconds <= 45);
  assert.equal(body.hub_pairing.status, "authenticated");
  assert.deepEqual(body.hub_pairing.scopes, ["status:read", "tasks:read"]);

  env.DB.hubStatus.checked_at = Math.floor(Date.now() / 1000) - 120;
  response = await call(env, "/mini-app/api/connection");
  body = await response.json();
  assert.equal(body.hub_pairing.status, "stale");
  assert.deepEqual(body.hub_pairing.scopes, ["status:read", "tasks:read"]);

  env.DB.lastSeenAt = Math.floor(Date.now() / 1000) - 60;
  response = await call(env, "/mini-app/api/connection");
  body = await response.json();
  assert.equal(body.local_bridge.online, false);

  const denied = await call(env, "/mini-app/api/connection", "GET", undefined, initData(OWNER_ID + 1));
  assert.equal(denied.status, 401);
});


test("creates encrypted tasks and memories and cancels reminders", async () => {
  const env = createEnv();
  const db = env.NATIVE_DB;

  let response = await call(env, "/mini-app/api/tasks", "POST", { title: "تمرین پایتون" });
  assert.equal(response.status, 201);
  const taskId = (await response.json()).id;
  assert.equal(db.tasks.length, 1);
  assert.notEqual(db.tasks[0].title_ciphertext, "تمرین پایتون");
  assert.equal(await decryptConversationPayload(db.tasks[0].title_ciphertext, KEY), "تمرین پایتون");

  response = await call(env, "/mini-app/api/tasks/" + taskId, "PATCH", { status: "done" });
  assert.equal(response.status, 200);
  assert.equal(db.tasks[0].status, "done");

  response = await call(env, "/mini-app/api/memories", "POST", { content: "یادداشت خصوصی" });
  assert.equal(response.status, 201);
  const memoryId = (await response.json()).id;
  assert.equal(await decryptConversationPayload(db.memories[0].content_ciphertext, KEY), "یادداشت خصوصی");

  response = await call(env, "/mini-app/api/memories/" + memoryId, "DELETE");
  assert.equal(response.status, 200);
  assert.equal(db.memories.length, 0);

  const dueAt = new Date(Date.now() + 10 * 60_000).toISOString();
  response = await call(env, "/mini-app/api/reminders", "POST", { content: "مرور درس شبکه", due_at: dueAt });
  assert.equal(response.status, 201);
  const reminderId = (await response.json()).id;
  assert.equal(await decryptConversationPayload(db.reminders[0].payload_ciphertext, KEY), "مرور درس شبکه");

  response = await call(env, "/mini-app/api/reminders/" + reminderId, "PATCH", { status: "cancelled" });
  assert.equal(response.status, 200);
  assert.equal(db.reminders[0].status, "cancelled");
});

test("rejects invalid reminder times and oversized task titles", async () => {
  const env = createEnv();
  let response = await call(env, "/mini-app/api/reminders", "POST", { content: "past", due_at: new Date(Date.now() - 10_000).toISOString() });
  assert.equal(response.status, 400);
  response = await call(env, "/mini-app/api/tasks", "POST", { title: "x".repeat(201) });
  assert.equal(response.status, 400);
});

test("dashboard returns decrypted owner data only after Telegram validation", async () => {
  const env = createEnv();
  const dueAt = new Date(Date.now() + 10 * 60_000).toISOString();
  const task = await call(env, "/mini-app/api/tasks", "POST", { title: "کار آزمایشی" });
  assert.equal(task.status, 201);
  const response = await call(env, "/mini-app/api/dashboard");
  const body = await response.json();
  assert.equal(response.status, 200);
  assert.equal(body.tasks[0].title, "کار آزمایشی");
  assert.equal(body.tasks.length, 1);
  assert.ok(Array.isArray(body.memories));
  assert.ok(Array.isArray(body.reminders));
});
