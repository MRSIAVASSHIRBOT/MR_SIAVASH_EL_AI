import assert from "node:assert/strict";
import test from "node:test";

import {
  decryptConversationPayload,
  handleNativeTelegramUpdate,
  runNativeScheduled,
} from "../src/native.js";

const OWNER_ID = 123456789;
const KEY = Buffer.alloc(32, 9).toString("base64url");
const NOW = 1_800_000_000_000;

function update(text, updateId = 9001, messageThreadId = 0) {
  return {
    update_id: updateId,
    message: {
      text,
      from: { id: OWNER_ID },
      chat: { id: OWNER_ID, type: "private" },
      ...(messageThreadId > 0 ? { message_thread_id: messageThreadId } : {}),
    },
  };
}

class ProductivityD1 {
  constructor() {
    this.tasks = [];
    this.memories = [];
    this.reminders = [];
  }

  prepare(sql) {
    const db = this;
    return {
      values: [],
      bind(...values) {
        this.values = values;
        return this;
      },
      async all() {
        if (sql.includes("FROM native_tasks")) {
          const [scope] = this.values;
          const threadId = sql.includes("message_thread_id = ?") ? this.values[1] : 0;
          return { results: db.tasks.filter(row => row.owner_scope === scope && (row.message_thread_id ?? 0) === threadId && row.status === "open").slice(0, 10) };
        }
        if (sql.includes("FROM native_memory_items")) {
          const [scope] = this.values;
          const threadId = sql.includes("message_thread_id = ?") ? this.values[1] : 0;
          return { results: db.memories.filter(row => row.owner_scope === scope && (row.message_thread_id ?? 0) === threadId).slice(0, 10) };
        }
        if (sql.includes("FROM native_reminders")) {
          const [scope] = this.values;
          const dueAt = sql.includes("due_at <= ?") ? this.values[1] : undefined;
          const threadId = sql.includes("message_thread_id = ?")
            ? this.values[1]
            : (dueAt === undefined ? 0 : null);
          return { results: db.reminders.filter(row =>
            row.owner_scope === scope &&
            (threadId === null || (row.message_thread_id ?? 0) === threadId) &&
            row.status === "pending" &&
            (dueAt === undefined || row.due_at <= dueAt)
          ).slice(0, 10) };
        }
        throw new Error("unexpected all query: " + sql);
      },
      async first() {
        throw new Error("unexpected first query: " + sql);
      },
      async run() {
        if (sql.includes("DELETE FROM native_conversation_messages") || sql.includes("DELETE FROM native_public_conversation_messages") || sql.includes("DELETE FROM native_rate_limits") || sql.includes("DELETE FROM native_poll_deliveries") || sql.includes("DELETE FROM native_topic_delete_confirmations") || sql.includes("DELETE FROM native_generation_controls") || sql.includes("DELETE FROM native_processed_updates") || sql.includes("DELETE FROM native_group_intel_edges") || sql.includes("DELETE FROM native_group_intel_consents") || sql.includes("DELETE FROM native_usage_daily_aggregates")) {
          return { meta: { changes: 0 } };
        }
        if (sql.includes("DELETE FROM native_tasks WHERE status = 'done'")) {
          const [cutoff] = this.values;
          const before = db.tasks.length;
          db.tasks = db.tasks.filter(item => !(item.status === "done" && item.updated_at < cutoff));
          return { meta: { changes: before - db.tasks.length } };
        }
        if (sql.includes("DELETE FROM native_reminders WHERE status IN")) {
          const [cutoff] = this.values;
          const before = db.reminders.length;
          db.reminders = db.reminders.filter(item => !(["sent", "cancelled", "failed"].includes(item.status) && item.updated_at < cutoff));
          return { meta: { changes: before - db.reminders.length } };
        }
        if (sql.includes("INSERT INTO native_tasks")) {
          const [task_id, owner_scope, title_ciphertext, created_at, updated_at] = this.values;
          const threadId = this.values.length === 6 ? this.values[5] : 0;
          db.tasks.push({ task_id, owner_scope, title_ciphertext, status: "open", created_at, updated_at, message_thread_id: threadId });
          return { meta: { changes: 1 } };
        }
        if (sql.includes("UPDATE native_tasks SET status = 'done'")) {
          const [updated_at, task_id, scope] = this.values;
          const threadId = sql.includes("message_thread_id = ?") ? this.values[3] : 0;
          const row = db.tasks.find(item => item.task_id === task_id && item.owner_scope === scope && (item.message_thread_id ?? 0) === threadId && item.status === "open");
          if (row) { row.status = "done"; row.updated_at = updated_at; }
          return { meta: { changes: row ? 1 : 0 } };
        }
        if (sql.includes("INSERT INTO native_memory_items")) {
          const [memory_id, owner_scope, content_ciphertext, created_at] = this.values;
          const threadId = this.values.length === 5 ? this.values[4] : 0;
          db.memories.push({ memory_id, owner_scope, content_ciphertext, created_at, message_thread_id: threadId });
          return { meta: { changes: 1 } };
        }
        if (sql.includes("DELETE FROM native_memory_items")) {
          const [memory_id, scope] = this.values;
          const threadId = sql.includes("message_thread_id = ?") ? this.values[2] : 0;
          const before = db.memories.length;
          db.memories = db.memories.filter(item => !(item.memory_id === memory_id && item.owner_scope === scope && (item.message_thread_id ?? 0) === threadId));
          return { meta: { changes: before - db.memories.length } };
        }
        if (sql.includes("INSERT INTO native_reminders")) {
          const [reminder_id, owner_scope, payload_ciphertext, due_at, created_at, updated_at] = this.values;
          const threadId = this.values.length === 7 ? this.values[6] : 0;
          db.reminders.push({ reminder_id, owner_scope, payload_ciphertext, due_at, status: "pending", lease_until: 0, created_at, updated_at, sent_at: null, failure_reason: null, message_thread_id: threadId });
          return { meta: { changes: 1 } };
        }
        if (sql.includes("UPDATE native_reminders SET status = 'cancelled'")) {
          const [updated_at, reminder_id, scope] = this.values;
          const threadId = sql.includes("message_thread_id = ?") ? this.values[3] : 0;
          const row = db.reminders.find(item => item.reminder_id === reminder_id && item.owner_scope === scope && (item.message_thread_id ?? 0) === threadId && item.status === "pending");
          if (row) { row.status = "cancelled"; row.updated_at = updated_at; }
          return { meta: { changes: row ? 1 : 0 } };
        }
        if (sql.includes("UPDATE native_reminders SET status = 'failed'") && sql.includes("WHERE owner_scope = ?")) {
          const [updated_at, scope, now] = this.values;
          let changes = 0;
          for (const row of db.reminders) {
            if (row.owner_scope === scope && row.status === "sending" && row.lease_until < now) {
              row.status = "failed";
              row.failure_reason = "delivery_unknown";
              row.lease_until = 0;
              row.updated_at = updated_at;
              changes += 1;
            }
          }
          return { meta: { changes } };
        }
        if (sql.includes("UPDATE native_reminders SET status = 'failed'") && sql.includes("WHERE reminder_id = ?")) {
          const [updated_at, reminder_id] = this.values;
          const row = db.reminders.find(item => item.reminder_id === reminder_id && item.status === "sending");
          if (row) { row.status = "failed"; row.failure_reason = "delivery_unknown"; row.updated_at = updated_at; row.lease_until = 0; }
          return { meta: { changes: row ? 1 : 0 } };
        }
        if (sql.includes("UPDATE native_reminders SET status = 'sending'")) {
          const [lease_until, updated_at, reminder_id, scope, now] = this.values;
          const row = db.reminders.find(item => item.reminder_id === reminder_id && item.owner_scope === scope && item.status === "pending" && item.lease_until <= now);
          if (row) { row.status = "sending"; row.lease_until = lease_until; row.updated_at = updated_at; }
          return { meta: { changes: row ? 1 : 0 } };
        }
        if (sql.includes("UPDATE native_reminders SET status = 'sent'")) {
          const [updated_at, sent_at, reminder_id] = this.values;
          const row = db.reminders.find(item => item.reminder_id === reminder_id && item.status === "sending");
          if (row) { row.status = "sent"; row.updated_at = updated_at; row.sent_at = sent_at; row.lease_until = 0; }
          return { meta: { changes: row ? 1 : 0 } };
        }
        throw new Error("unexpected run query: " + sql);
      },
    };
  }
}

function environment(db = new ProductivityD1()) {
  return {
    ALLOWED_TELEGRAM_USER_ID: String(OWNER_ID),
    QUEUE_ENCRYPTION_KEY: KEY,
    NATIVE_DB: db,
    TELEGRAM_BOT_TOKEN: "test-token",
  };
}

test("creates, lists, and completes owner tasks with encrypted titles", async () => {
  const db = new ProductivityD1();
  const env = environment(db);
  const sent = [];
  const deps = { now: () => NOW, sendMessage: async (_env, _chatId, text) => sent.push(text) };

  assert.equal((await handleNativeTelegramUpdate(env, update("/task تمرین پایتون"), deps)).status, "task_created");
  assert.equal(db.tasks.length, 1);
  assert.notEqual(db.tasks[0].title_ciphertext, "تمرین پایتون");
  assert.equal(await decryptConversationPayload(db.tasks[0].title_ciphertext, KEY), "تمرین پایتون");

  assert.equal((await handleNativeTelegramUpdate(env, update("/tasks", 9002), deps)).status, "tasks_listed");
  assert.match(sent.at(-1), /تمرین پایتون/);

  const id = db.tasks[0].task_id;
  assert.equal((await handleNativeTelegramUpdate(env, update("/done " + id, 9003), deps)).status, "task_completed");
  assert.equal(db.tasks[0].status, "done");
});

test("stores, lists, and forgets encrypted memory entries", async () => {
  const db = new ProductivityD1();
  const env = environment(db);
  const sent = [];
  const deps = { now: () => NOW, sendMessage: async (_env, _chatId, text) => sent.push(text) };

  assert.equal((await handleNativeTelegramUpdate(env, update("/memory ترجیح من توضیح فارسی است"), deps)).status, "memory_saved");
  assert.equal(db.memories.length, 1);
  assert.equal(await decryptConversationPayload(db.memories[0].content_ciphertext, KEY), "ترجیح من توضیح فارسی است");

  assert.equal((await handleNativeTelegramUpdate(env, update("/memories", 9002), deps)).status, "memories_listed");
  assert.match(sent.at(-1), /توضیح فارسی/);

  const id = db.memories[0].memory_id;
  assert.equal((await handleNativeTelegramUpdate(env, update("/forget " + id, 9003), deps)).status, "memory_forgotten");
  assert.equal(db.memories.length, 0);
});


test("tasks, memories and reminders remain scoped to private topics and reminder delivery returns to its topic", async () => {
  const db = new ProductivityD1();
  const env = environment(db);
  const sent = [];
  const deps = {
    now: () => NOW,
    sendMessage: async (_env, chatId, text, _markup, _parseMode, _ephemeral, threadId) => {
      sent.push({ chatId, text, threadId: threadId ?? 0 });
    },
  };

  const taskA = await handleNativeTelegramUpdate(env, update("/task Topic A only", 9101, 101), deps);
  const taskB = await handleNativeTelegramUpdate(env, update("/task Topic B only", 9102, 202), deps);
  assert.equal(taskA.status, "task_created");
  assert.equal(taskB.status, "task_created");
  assert.deepEqual(db.tasks.map(row => row.message_thread_id), [101, 202]);

  const aTasks = await handleNativeTelegramUpdate(env, update("/tasks", 9103, 101), deps);
  assert.equal(aTasks.count, 1);
  assert.match(sent.at(-1).text, /Topic A only/);
  assert.doesNotMatch(sent.at(-1).text, /Topic B only/);
  const crossTopicComplete = await handleNativeTelegramUpdate(env, update("/done " + taskA.id, 9104, 202), deps);
  assert.equal(crossTopicComplete.status, "task_not_found");
  const completed = await handleNativeTelegramUpdate(env, update("/done " + taskA.id, 9105, 101), deps);
  assert.equal(completed.status, "task_completed");

  await handleNativeTelegramUpdate(env, update("/memory Topic A memory", 9111, 101), deps);
  await handleNativeTelegramUpdate(env, update("/memory Topic B memory", 9112, 202), deps);
  const aMemories = await handleNativeTelegramUpdate(env, update("/memories", 9113, 101), deps);
  assert.equal(aMemories.count, 1);
  assert.match(sent.at(-1).text, /Topic A memory/);
  assert.doesNotMatch(sent.at(-1).text, /Topic B memory/);

  const due = new Date(NOW + 120000).toISOString();
  await handleNativeTelegramUpdate(env, update("/remind " + due + " | Topic A reminder", 9121, 101), deps);
  await handleNativeTelegramUpdate(env, update("/remind " + due + " | Topic B reminder", 9122, 202), deps);
  const aReminders = await handleNativeTelegramUpdate(env, update("/reminders", 9123, 101), deps);
  assert.equal(aReminders.count, 1);
  assert.match(sent.at(-1).text, /Topic A reminder/);
  assert.doesNotMatch(sent.at(-1).text, /Topic B reminder/);

  await runNativeScheduled(env, NOW + 180000, deps, { cleanup: false });
  const delivered = sent.filter(item => item.text.startsWith("⏰ یادآوری:"));
  assert.deepEqual(delivered.map(item => item.threadId).sort((a,b) => a-b), [101, 202]);
  assert.match(delivered.find(item => item.threadId === 101).text, /Topic A reminder/);
  assert.match(delivered.find(item => item.threadId === 202).text, /Topic B reminder/);
  assert.ok(db.reminders.every(row => row.status === "sent"));
});

test("creates, lists, and cancels timezone-aware reminders", async () => {
  const db = new ProductivityD1();
  const env = environment(db);
  const sent = [];
  const deps = { now: () => NOW, sendMessage: async (_env, _chatId, text) => sent.push(text) };
  const due = new Date(NOW + 120_000).toISOString();

  assert.equal((await handleNativeTelegramUpdate(env, update("/remind " + due + " | مرور ریاضی"), deps)).status, "reminder_created");
  assert.equal(db.reminders.length, 1);
  assert.equal(await decryptConversationPayload(db.reminders[0].payload_ciphertext, KEY), "مرور ریاضی");

  assert.equal((await handleNativeTelegramUpdate(env, update("/reminders", 9002), deps)).status, "reminders_listed");
  assert.match(sent.at(-1), /مرور ریاضی/);

  const id = db.reminders[0].reminder_id;
  assert.equal((await handleNativeTelegramUpdate(env, update("/cancelremind " + id, 9003), deps)).status, "reminder_cancelled");
  assert.equal(db.reminders[0].status, "cancelled");
});

test("scheduled reminders are delivered once and marked sent", async () => {
  const db = new ProductivityD1();
  const env = environment(db);
  const sent = [];
  const due = Math.floor(NOW / 1000) - 1;
  const ciphertext = await (await import("../src/native.js")).encryptConversationPayload("آب خوردن", KEY);
  db.reminders.push({
    reminder_id: "rem-1",
    owner_scope: "owner",
    payload_ciphertext: ciphertext,
    due_at: due,
    status: "pending",
    lease_until: 0,
    created_at: due - 10,
    updated_at: due - 10,
    sent_at: null,
    failure_reason: null,
  });
  const deps = { sendMessage: async (_env, chatId, text) => sent.push({ chatId, text }) };

  await runNativeScheduled(env, NOW, deps);
  await runNativeScheduled(env, NOW + 60_000, deps);
  assert.equal(sent.length, 1);
  assert.equal(sent[0].chatId, OWNER_ID);
  assert.match(sent[0].text, /آب خوردن/);
  assert.equal(db.reminders[0].status, "sent");
});

test("ambiguous reminder delivery is quarantined and never retried", async () => {
  const db = new ProductivityD1();
  const env = environment(db);
  const ciphertext = await (await import("../src/native.js")).encryptConversationPayload("ارسال آزمایشی", KEY);
  db.reminders.push({
    reminder_id: "rem-2",
    owner_scope: "owner",
    payload_ciphertext: ciphertext,
    due_at: Math.floor(NOW / 1000) - 1,
    status: "pending",
    lease_until: 0,
    created_at: Math.floor(NOW / 1000) - 10,
    updated_at: Math.floor(NOW / 1000) - 10,
    sent_at: null,
    failure_reason: null,
  });
  let attempts = 0;
  const deps = { sendMessage: async () => { attempts += 1; throw new Error("network timeout"); } };

  await runNativeScheduled(env, NOW, deps);
  await runNativeScheduled(env, NOW + 60_000, deps);
  assert.equal(attempts, 1);
  assert.equal(db.reminders[0].status, "failed");
  assert.equal(db.reminders[0].failure_reason, "delivery_unknown");
});
