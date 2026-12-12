import assert from "node:assert/strict";
import test from "node:test";

import {
  OWNER_ONLY_BOT_COMMANDS,
  handleNativeBusinessCallback,
  handleNativeBusinessUpdate,
  handleNativeTelegramUpdate,
} from "../src/native.js";

const OWNER_ID = 123456789;
const CUSTOMER_ID = 987654321;
const KEY = Buffer.alloc(32, 19).toString("base64url");
const NOW = 1_800_000_000_000;

function connection(rights = {}) {
  return {
    id: "business-connection-1",
    user: { id: OWNER_ID, is_bot: false },
    user_chat_id: OWNER_ID,
    date: 1_800_000_000,
    is_enabled: true,
    rights,
  };
}

function ownerUpdate(text, updateId = 20, userId = OWNER_ID) {
  return {
    update_id: updateId,
    message: {
      text,
      from: { id: userId },
      chat: { id: userId, type: "private" },
    },
  };
}

function customerUpdate(overrides = {}, updateId = 30) {
  return {
    update_id: updateId,
    business_message: {
      business_connection_id: "business-connection-1",
      message_id: 501,
      date: 1_800_000_001,
      chat: { id: CUSTOMER_ID, type: "private" },
      from: { id: CUSTOMER_ID, is_bot: false },
      text: "این متن نباید ذخیره یا وارد حافظه شود.",
      ...overrides,
    },
  };
}

class BusinessD1 {
  constructor() {
    this.connections = new Map();
    this.preferences = null;
    this.attempts = new Map();
    this.drafts = new Map();
    this.quickReplies = new Map();
    this.rateCounts = new Map();
    this.autonomyPreferences = null;
    this.contactPolicies = new Map();
    this.customerSessions = new Map();
    this.styleExamples = new Map();
    this.automationLogs = new Map();
  }

  prepare(sql) {
    const db = this;
    let values = [];
    return {
      bind(...args) {
        values = args;
        return this;
      },
      async all() {
        if (sql.includes("FROM native_business_connections WHERE business_user_id=?")) {
          const [ownerId] = values;
          return {
            results: [...db.connections.values()]
              .filter((row) => row.business_user_id === ownerId)
              .sort((a, b) => b.updated_at - a.updated_at)
              .slice(0, 10)
              .map((row) => ({ ...row })),
          };
        }
        if (sql.includes("FROM native_business_quick_replies")) {
          const [ownerScope] = values;
          return {
            results: [...db.quickReplies.values()]
              .filter((row) => row.owner_scope === ownerScope)
              .sort((a, b) => a.shortcut_key.localeCompare(b.shortcut_key))
              .slice(0, 20)
              .map((row) => ({ ...row })),
          };
        }
        if (sql.includes("FROM native_business_style_examples")) {
          const [ownerScope, expiresAt, limit] = values;
          return {
            results: [...db.styleExamples.values()]
              .filter((row) => row.owner_scope === ownerScope && row.expires_at > expiresAt)
              .sort((a, b) => b.created_at - a.created_at)
              .slice(0, limit)
              .map((row) => ({ sample_ciphertext: row.sample_ciphertext })),
          };
        }
        if (sql.includes("FROM native_business_automation_logs") && sql.includes("GROUP BY outcome")) {
          const [since] = values;
          const counts = new Map();
          for (const row of db.automationLogs.values()) {
            if (row.created_at >= since) counts.set(row.outcome, (counts.get(row.outcome) || 0) + 1);
          }
          return { results: [...counts].map(([outcome, total]) => ({ outcome, total })) };
        }
        if (sql.includes("FROM native_business_contact_policies") && sql.includes("GROUP BY policy")) {
          const counts = new Map();
          for (const row of db.contactPolicies.values()) counts.set(row.policy, (counts.get(row.policy) || 0) + 1);
          return { results: [...counts].map(([policy, total]) => ({ policy, total })) };
        }
        if (sql.includes("FROM native_business_contact_policies")) {
          return { results: [...db.contactPolicies.values()].map((row) => ({ ...row })) };
        }
        throw new Error("unexpected BusinessD1 all query: " + sql);
      },
      async first() {
        if (sql.includes("FROM native_business_connections") && sql.includes("WHERE connection_id=?")) {
          const [connectionId, ownerId] = values;
          const row = db.connections.get(connectionId);
          return row && row.business_user_id === ownerId ? { ...row } : null;
        }
        if (sql.includes("FROM native_business_auto_reply_preferences")) {
          return db.preferences ? { ...db.preferences } : null;
        }
        if (sql.includes("FROM native_business_autonomy_preferences")) {
          return db.autonomyPreferences ? { ...db.autonomyPreferences } : null;
        }
        if (sql.includes("FROM native_business_customer_sessions")) {
          const [connectionId, customerHash] = values;
          const row = db.customerSessions.get(connectionId + ":" + customerHash);
          return row ? { ...row } : null;
        }
        if (sql.includes("FROM native_business_contact_policies") && sql.includes("WHERE connection_id=?")) {
          const [connectionId, customerHash] = values;
          const row = db.contactPolicies.get(connectionId + ":" + customerHash);
          return row ? { ...row } : null;
        }
        if (sql.includes("FROM native_business_automation_logs") && sql.includes("COUNT(*)")) {
          return { total: db.automationLogs.size };
        }
        if (sql.includes("FROM native_model_preferences")) return null;
        if (sql.startsWith("INSERT INTO native_business_auto_reply_attempts")) {
          const [connectionId, chatHash, updateId, attemptedAt, cooldown] = values;
          const key = connectionId + ":" + chatHash;
          const prior = db.attempts.get(key);
          if (prior && (
            prior.last_update_id >= updateId ||
            prior.attempted_at > attemptedAt - cooldown
          )) return null;
          db.attempts.set(key, {
            connection_id: connectionId,
            customer_chat_hash: chatHash,
            last_update_id: updateId,
            attempted_at: attemptedAt,
            outcome: "sending",
          });
          return { customer_chat_hash: chatHash };
        }
        if (sql.includes("FROM native_business_reply_drafts")) {
          const [draftId, ownerScope] = values;
          const row = db.drafts.get(draftId);
          return row && row.owner_scope === ownerScope ? { ...row } : null;
        }
        if (sql.startsWith("UPDATE native_business_reply_drafts SET status='sending'")) {
          const [updatedAt, draftId, ownerScope, expiresAt] = values;
          const row = db.drafts.get(draftId);
          if (!row || row.owner_scope !== ownerScope || row.status !== "pending" || row.expires_at <= expiresAt) return null;
          row.status = "sending";
          row.updated_at = updatedAt;
          return { draft_id: draftId };
        }
        if (sql.includes("FROM native_business_quick_replies")) {
          const [ownerScope, key] = values;
          const row = db.quickReplies.get(ownerScope + ":" + key);
          return row ? { ...row } : null;
        }
        if (sql.startsWith("INSERT INTO native_rate_limits")) {
          const [scope, windowStart] = values;
          const prior = db.rateCounts.get(scope);
          const count = prior && prior.window_start === windowStart ? prior.request_count + 1 : 1;
          db.rateCounts.set(scope, { window_start: windowStart, request_count: count });
          return { request_count: count };
        }
        throw new Error("unexpected BusinessD1 first query: " + sql);
      },
      async run() {
        if (sql.startsWith("INSERT OR IGNORE INTO native_business_automation_logs")) {
          const [connectionId, customerHash, updateId, outcome, reasonCode, modelId, createdAt, expiresAt] = values.length === 8
            ? values
            : [values[0], values[1], values[2], "processing", "pending", null, values[3], values[4]];
          if (db.automationLogs.has(updateId)) return { meta: { changes: 0 } };
          db.automationLogs.set(updateId, {
            connection_id: connectionId,
            customer_chat_hash: customerHash,
            update_id: updateId,
            outcome,
            reason_code: reasonCode,
            model_id: modelId,
            created_at: createdAt,
            expires_at: expiresAt,
          });
          return { meta: { changes: 1 } };
        }
        if (sql.startsWith("INSERT INTO native_business_autonomy_preferences")) {
          const [ownerScope, level, styleEnabled, updatedAt] = values;
          db.autonomyPreferences = {
            owner_scope: ownerScope,
            autonomy_level: level,
            style_learning_enabled: styleEnabled,
            updated_at: updatedAt,
          };
          return { meta: { changes: 1 } };
        }
        if (sql.startsWith("INSERT INTO native_business_contact_policies")) {
          const [connectionId, customerHash, policy, updatedAt] = values;
          db.contactPolicies.set(connectionId + ":" + customerHash, {
            connection_id: connectionId,
            customer_chat_hash: customerHash,
            policy,
            updated_at: updatedAt,
          });
          return { meta: { changes: 1 } };
        }
        if (sql.startsWith("INSERT INTO native_business_customer_sessions")) {
          const [connectionId, customerHash, ciphertext, updateId, disclosure, updatedAt, expiresAt] = values;
          const key = connectionId + ":" + customerHash;
          const prior = db.customerSessions.get(key);
          db.customerSessions.set(key, {
            connection_id: connectionId,
            customer_chat_hash: customerHash,
            context_ciphertext: ciphertext,
            last_update_id: Math.max(prior?.last_update_id ?? -1, updateId),
            disclosure_sent: Math.max(prior?.disclosure_sent ?? 0, disclosure),
            updated_at: updatedAt,
            expires_at: expiresAt,
          });
          return { meta: { changes: 1 } };
        }
        if (sql.startsWith("INSERT INTO native_business_style_examples")) {
          const [ownerScope, sampleId, ciphertext, createdAt, expiresAt] = values;
          db.styleExamples.set(sampleId, {
            owner_scope: ownerScope,
            sample_id: sampleId,
            sample_ciphertext: ciphertext,
            created_at: createdAt,
            expires_at: expiresAt,
          });
          return { meta: { changes: 1 } };
        }
        if (sql.startsWith("UPDATE native_business_automation_logs")) {
          const [outcome, reasonCode, modelId, createdAt, expiresAt, updateId] = values;
          const row = db.automationLogs.get(updateId);
          if (row && row.outcome === "processing") {
            Object.assign(row, { outcome, reason_code: reasonCode, model_id: modelId, created_at: createdAt, expires_at: expiresAt });
          }
          return { meta: { changes: row ? 1 : 0 } };
        }
        if (sql.startsWith("DELETE FROM native_business_contact_policies")) {
          const [connectionId, customerHash] = values;
          return { meta: { changes: db.contactPolicies.delete(connectionId + ":" + customerHash) ? 1 : 0 } };
        }
        if (sql.startsWith("DELETE FROM native_business_customer_sessions")) {
          const [connectionId, customerHash] = values;
          return { meta: { changes: db.customerSessions.delete(connectionId + ":" + customerHash) ? 1 : 0 } };
        }
        if (sql.startsWith("DELETE FROM native_business_style_examples")) {
          const [ownerScope, _ownerScopeAgain, limit] = values;
          const rows = [...db.styleExamples.values()]
            .filter((row) => row.owner_scope === ownerScope)
            .sort((a, b) => b.created_at - a.created_at);
          for (const row of rows.slice(limit)) db.styleExamples.delete(row.sample_id);
          return { meta: { changes: Math.max(0, rows.length - limit) } };
        }
        if (sql.startsWith("DELETE FROM native_business_automation_logs")) {
          const [expiresAt] = values;
          let changes = 0;
          for (const [id, row] of db.automationLogs) {
            if (row.expires_at <= expiresAt) { db.automationLogs.delete(id); changes += 1; }
          }
          return { meta: { changes } };
        }
        if (sql.startsWith("INSERT INTO native_business_connections")) {
          const [connectionId, businessUserId, userChatId, connectedAt, updatedAt, updateId, enabled, rightsJson] = values;
          const prior = db.connections.get(connectionId);
          if (!prior || (
            prior.business_user_id === businessUserId &&
            prior.last_update_id < updateId
          )) {
            db.connections.set(connectionId, {
              connection_id: connectionId,
              business_user_id: businessUserId,
              user_chat_id: userChatId,
              connected_at: connectedAt,
              updated_at: updatedAt,
              last_update_id: updateId,
              is_enabled: enabled,
              rights_json: rightsJson,
            });
          }
          return { meta: { changes: 1 } };
        }
        if (sql.startsWith("INSERT INTO native_business_auto_reply_preferences")) {
          const [ownerScope, enabled, ciphertext, cooldown, aiEnabled, readEnabled, updatedAt] = values;
          db.preferences = {
            owner_scope: ownerScope,
            enabled,
            reply_ciphertext: ciphertext,
            cooldown_seconds: cooldown,
            ai_suggestions_enabled: aiEnabled,
            auto_read_enabled: readEnabled,
            updated_at: updatedAt,
          };
          return { meta: { changes: 1 } };
        }
        if (sql.startsWith("UPDATE native_business_auto_reply_preferences")) {
          const [enabled, ciphertext, cooldown, aiEnabled, readEnabled, updatedAt, ownerScope] = values;
          assert.equal(ownerScope, "owner");
          if (db.preferences) {
            db.preferences = {
              ...db.preferences,
              enabled,
              reply_ciphertext: ciphertext,
              cooldown_seconds: cooldown,
              ai_suggestions_enabled: aiEnabled,
              auto_read_enabled: readEnabled,
              updated_at: updatedAt,
            };
          }
          return { meta: { changes: db.preferences ? 1 : 0 } };
        }
        if (sql.startsWith("UPDATE native_business_auto_reply_attempts")) {
          const outcome = sql.includes("delivery_unknown") ? "delivery_unknown" : "sent";
          const [connectionId, chatHash, updateId] = values;
          const row = db.attempts.get(connectionId + ":" + chatHash);
          if (row && row.last_update_id === updateId) row.outcome = outcome;
          return { meta: { changes: row ? 1 : 0 } };
        }
        if (sql.startsWith("INSERT OR IGNORE INTO native_business_reply_drafts")) {
          const [draftId, ownerScope, updateId, payloadCiphertext, expiresAt, createdAt, updatedAt] = values;
          if ([...db.drafts.values()].some((row) => row.owner_scope === ownerScope && row.update_id === updateId)) {
            return { meta: { changes: 0 } };
          }
          db.drafts.set(draftId, {
            draft_id: draftId,
            owner_scope: ownerScope,
            update_id: updateId,
            payload_ciphertext: payloadCiphertext,
            status: "pending",
            expires_at: expiresAt,
            created_at: createdAt,
            updated_at: updatedAt,
          });
          return { meta: { changes: 1 } };
        }
        if (sql.startsWith("UPDATE native_business_reply_drafts SET status='dismissed'")) {
          const [updatedAt, draftId, ownerScope, expiresAt] = values;
          const row = db.drafts.get(draftId);
          if (!row || row.owner_scope !== ownerScope || row.status !== "pending" || row.expires_at <= expiresAt) {
            return { meta: { changes: 0 } };
          }
          row.status = "dismissed";
          row.updated_at = updatedAt;
          return { meta: { changes: 1 } };
        }
        if (sql.startsWith("UPDATE native_business_reply_drafts SET status=?")) {
          const [status, updatedAt, draftId, ownerScope] = values;
          const row = db.drafts.get(draftId);
          if (!row || row.owner_scope !== ownerScope || row.status !== "sending") return { meta: { changes: 0 } };
          row.status = status;
          row.updated_at = updatedAt;
          return { meta: { changes: 1 } };
        }
        if (sql.startsWith("INSERT INTO native_business_quick_replies")) {
          const [ownerScope, key, textCiphertext, createdAt, updatedAt] = values;
          const id = ownerScope + ":" + key;
          const prior = db.quickReplies.get(id);
          db.quickReplies.set(id, {
            owner_scope: ownerScope,
            shortcut_key: key,
            text_ciphertext: textCiphertext,
            created_at: prior?.created_at || createdAt,
            updated_at: updatedAt,
          });
          return { meta: { changes: 1 } };
        }
        if (sql.startsWith("DELETE FROM native_business_quick_replies")) {
          const [ownerScope, key] = values;
          const changes = db.quickReplies.delete(ownerScope + ":" + key) ? 1 : 0;
          return { meta: { changes } };
        }
        throw new Error("unexpected BusinessD1 run query: " + sql);
      },
    };
  }
}
function environment(db = new BusinessD1()) {
  return {
    ALLOWED_TELEGRAM_USER_ID: String(OWNER_ID),
    QUEUE_ENCRYPTION_KEY: KEY,
    NATIVE_DB: db,
    TELEGRAM_BUSINESS_UPDATES_ENABLED: "true",
    AI_MODEL: "@cf/meta/llama-3.1-8b-instruct-fast",
    AI: { run: async () => ({ response: "" }) },
  };
}

function dependencies(currentConnection, calls = [], ownerReplies = [], runAI = undefined) {
  return {
    now: () => NOW,
    ...(runAI ? { runAI } : {}),
    sendMessage: async (_env, _chatId, text) => ownerReplies.push(text),
    telegramMethod: async (_env, method, params) => {
      calls.push({ method, params });
      if (method === "getBusinessConnection") return currentConnection;
      if (method === "sendMessage") return { message_id: 900 };
      if (method === "readBusinessMessage" || method === "sendSticker") return true;
      if (method === "setBusinessAccountBio" || method === "setBusinessAccountName") return true;
      throw new Error("unexpected Telegram method: " + method);
    },
  };
}

async function registerConnection(env, rights = {}) {
  return handleNativeBusinessUpdate(env, {
    update_id: 10,
    business_connection: connection(rights),
  }, { now: () => NOW });
}

test("Business reply and assistant commands are exposed in the owner Telegram command catalogue", () => {
  const names = OWNER_ONLY_BOT_COMMANDS.map((item) => item.command);
  const commands = new Set(names);
  for (const command of ["bizread", "bizsuggest", "bizsummarize", "biztranslate", "bizsticker"]) {
    assert.ok(commands.has(command), command + " must be discoverable from the Telegram menu");
  }
  assert.equal(commands.size, names.length, "owner command names must be unique");
  for (const item of OWNER_ONLY_BOT_COMMANDS) {
    assert.match(item.command, /^[a-z0-9_]{1,32}$/);
    assert.ok(item.description.length > 0 && item.description.length <= 256);
  }
});

test("Business connection events are owner-bound and persist only the permission snapshot", async () => {
  const db = new BusinessD1();
  const env = environment(db);
  const accepted = await registerConnection(env, {
    can_read_messages: true,
    can_reply: true,
    can_edit_bio: false,
  });
  assert.equal(accepted.status, "business_connection_recorded");

  const row = db.connections.get("business-connection-1");
  assert.equal(row.business_user_id, OWNER_ID);
  assert.deepEqual(JSON.parse(row.rights_json), {
    can_reply: true,
    can_read_messages: true,
    can_edit_bio: false,
  });
  assert.equal(JSON.stringify(row).includes("این متن"), false);

  const rejected = await handleNativeBusinessUpdate(env, {
    update_id: 11,
    business_connection: {
      ...connection({ can_reply: true }),
      user: { id: OWNER_ID + 1 },
    },
  }, { now: () => NOW + 1000 });
  assert.equal(rejected.status, "business_connection_rejected");
  assert.equal(db.connections.size, 1);
});

test("Business away reply is opt-in, encrypted, and throttled per customer", async () => {
  const db = new BusinessD1();
  const env = environment(db);
  await registerConnection(env, { can_read_messages: true, can_reply: true });

  const calls = [];
  const ownerReplies = [];
  const deps = dependencies(connection({ can_read_messages: true, can_reply: true }), calls, ownerReplies);

  const saved = await handleNativeTelegramUpdate(env, ownerUpdate("/bizafk set در حال حاضر امکان پاسخ‌گویی ندارم."), deps);
  assert.equal(saved.status, "business_auto_reply_saved");
  assert.equal(db.preferences.enabled, 0);
  assert.notEqual(db.preferences.reply_ciphertext, "در حال حاضر امکان پاسخ‌گویی ندارم.");

  const disabled = await handleNativeBusinessUpdate(env, customerUpdate(), deps);
  assert.equal(disabled.status, "business_auto_reply_disabled");
  assert.equal(calls.some((call) => call.method === "sendMessage"), false);

  const enabled = await handleNativeTelegramUpdate(env, ownerUpdate("/bizafk on", 21), deps);
  assert.equal(enabled.status, "business_auto_reply_enabled");
  assert.equal(db.preferences.enabled, 1);

  const first = await handleNativeBusinessUpdate(env, customerUpdate(), deps);
  assert.equal(first.status, "business_auto_reply_sent");
  const sends = calls.filter((call) => call.method === "sendMessage");
  assert.equal(sends.length, 1);
  assert.equal(sends[0].params.business_connection_id, "business-connection-1");
  assert.equal(sends[0].params.chat_id, CUSTOMER_ID);
  assert.equal(sends[0].params.text, "در حال حاضر امکان پاسخ‌گویی ندارم.");

  const duplicate = await handleNativeBusinessUpdate(env, customerUpdate(), deps);
  assert.equal(duplicate.status, "business_auto_reply_throttled");
  const laterMessage = await handleNativeBusinessUpdate(env, customerUpdate({}, 31), deps);
  assert.equal(laterMessage.status, "business_auto_reply_throttled");
  assert.equal(calls.filter((call) => call.method === "sendMessage").length, 1);
  assert.equal([...db.attempts.values()][0].outcome, "sent");
});

test("Business auto reply rejects non-private, outgoing, bot, and read-only messages", async () => {
  const db = new BusinessD1();
  const env = environment(db);
  await registerConnection(env, { can_read_messages: true, can_reply: true });
  const calls = [];
  const ownerReplies = [];
  const deps = dependencies(connection({ can_read_messages: true, can_reply: true }), calls, ownerReplies);
  await handleNativeTelegramUpdate(env, ownerUpdate("/bizafk set پاسخ"), deps);
  await handleNativeTelegramUpdate(env, ownerUpdate("/bizafk on", 22), deps);

  const group = await handleNativeBusinessUpdate(env, customerUpdate({ chat: { id: -1001, type: "supergroup" } }), deps);
  const outgoing = await handleNativeBusinessUpdate(env, customerUpdate({ is_from_business_account: true }), deps);
  const bot = await handleNativeBusinessUpdate(env, customerUpdate({ from: { id: CUSTOMER_ID, is_bot: true } }), deps);
  assert.equal(group.status, "business_customer_rejected");
  assert.equal(outgoing.status, "business_customer_rejected");
  assert.equal(bot.status, "business_customer_rejected");
  assert.equal(calls.some((call) => call.method === "sendMessage"), false);

  const readOnlyDeps = dependencies(connection({ can_read_messages: true, can_reply: false }), calls, ownerReplies);
  const denied = await handleNativeBusinessUpdate(env, customerUpdate({}, 40), readOnlyDeps);
  assert.equal(denied.status, "business_reply_permission_missing");
  assert.equal(calls.some((call) => call.method === "sendMessage"), false);
});

test("Business profile changes require the matching live permission", async () => {
  const db = new BusinessD1();
  const env = environment(db);
  await registerConnection(env, {
    can_read_messages: true,
    can_reply: true,
    can_edit_bio: true,
    can_edit_name: true,
  });
  const calls = [];
  const ownerReplies = [];
  const deps = dependencies(connection({
    can_read_messages: true,
    can_reply: true,
    can_edit_bio: true,
    can_edit_name: true,
  }), calls, ownerReplies);

  const bio = await handleNativeTelegramUpdate(env, ownerUpdate("/bizbio متن معرفی"), deps);
  const name = await handleNativeTelegramUpdate(env, ownerUpdate("/bizname سیاوش | رضایی", 23), deps);
  assert.equal(bio.status, "business_bio_updated");
  assert.equal(name.status, "business_name_updated");
  assert.deepEqual(calls.filter((call) => call.method.startsWith("setBusinessAccount")).map((call) => call.params), [
    { business_connection_id: "business-connection-1", bio: "متن معرفی" },
    { business_connection_id: "business-connection-1", first_name: "سیاوش", last_name: "رضایی" },
  ]);
});

test("Non-owners cannot configure Business automation", async () => {
  const db = new BusinessD1();
  const env = environment(db);
  const sent = [];
  const calls = [];
  const result = await handleNativeTelegramUpdate(env, ownerUpdate("/bizafk on", 30, CUSTOMER_ID), {
    sendMessage: async (_env, _chatId, text) => sent.push(text),
    telegramMethod: async (_env, method, params) => calls.push({ method, params }),
  });
  assert.equal(result.status, "owner_only");
  assert.equal(db.preferences, null);
  assert.equal(calls.length, 0);
  assert.match(sent[0], /فقط برای مالک/);
});


test("Business AI suggestions are Persian, encrypted, private to owner, and never sent without approval", async () => {
  const db = new BusinessD1();
  const env = environment(db);
  await registerConnection(env, { can_read_messages: true, can_reply: true });
  const calls = [];
  const ownerReplies = [];
  const runAI = async (_env, _model, input) => {
    assert.match(input.messages[1].content, /customer_message/);
    return JSON.stringify({
      suggestions: [
        "سلام، خوشحالیم که پیام دادید. چطور می‌توانیم کمک کنیم؟",
        "درود، از پیام شما سپاسگزاریم. لطفاً جزئیات بیشتری بفرمایید.",
        "سلام، لطفاً بیشتر توضیح می‌دهید؟",
      ],
    });
  };
  const deps = dependencies(connection({ can_read_messages: true, can_reply: true }), calls, ownerReplies, runAI);

  const enabled = await handleNativeTelegramUpdate(env, ownerUpdate("/bizassist on"), deps);
  assert.equal(enabled.status, "business_assist_enabled");
  assert.equal(db.preferences.ai_suggestions_enabled, 1);

  const result = await handleNativeBusinessUpdate(env, customerUpdate(), deps);
  assert.equal(result.status, "business_suggestions_created");
  assert.equal(db.drafts.size, 1);
  const draft = [...db.drafts.values()][0];
  assert.equal(draft.status, "pending");
  assert.doesNotMatch(draft.payload_ciphertext, /این متن نباید ذخیره/);

  const ownerNotice = calls.find((call) =>
    call.method === "sendMessage" && call.params.chat_id === OWNER_ID && call.params.reply_markup
  );
  assert.ok(ownerNotice);
  assert.equal(ownerNotice.params.reply_markup.inline_keyboard.length, 4);
  assert.match(ownerNotice.params.text, /پیشنهاد پاسخ فارسی/);
  assert.equal(calls.some((call) =>
    call.method === "sendMessage" && call.params.chat_id === CUSTOMER_ID
  ), false);
});

test("Business suggestion callback sends only the selected reply once through the same Business connection", async () => {
  const db = new BusinessD1();
  const env = environment(db);
  await registerConnection(env, { can_read_messages: true, can_reply: true });
  const calls = [];
  const runAI = async () => JSON.stringify({
    suggestions: ["پاسخ دوستانه", "پاسخ رسمی", "پاسخ کوتاه"],
  });
  const deps = dependencies(connection({ can_read_messages: true, can_reply: true }), calls, [], runAI);
  await handleNativeTelegramUpdate(env, ownerUpdate("/bizassist on"), deps);
  const generated = await handleNativeBusinessUpdate(env, customerUpdate({}, 301), deps);
  assert.equal(generated.status, "business_suggestions_created");

  const ownerNotice = calls.find((call) => call.method === "sendMessage" && call.params.reply_markup);
  const callbackData = ownerNotice.params.reply_markup.inline_keyboard[1][0].callback_data;
  const callbackUpdate = {
    update_id: 302,
    callback_query: {
      id: "callback-business-1",
      from: { id: OWNER_ID },
      message: { chat: { id: OWNER_ID, type: "private" } },
      data: callbackData,
    },
  };
  const handled = await handleNativeBusinessCallback(env, callbackUpdate, deps);
  assert.equal(handled, true);
  const customerSends = calls.filter((call) =>
    call.method === "sendMessage" &&
    call.params.business_connection_id === "business-connection-1" &&
    call.params.chat_id === CUSTOMER_ID
  );
  assert.equal(customerSends.length, 1);
  assert.equal(customerSends[0].params.text, "پاسخ رسمی");
  assert.equal(customerSends[0].params.reply_parameters.message_id, 501);
  assert.equal([...db.drafts.values()][0].status, "sent");

  await handleNativeBusinessCallback(env, callbackUpdate, deps);
  assert.equal(calls.filter((call) =>
    call.method === "sendMessage" &&
    call.params.business_connection_id === "business-connection-1" &&
    call.params.chat_id === CUSTOMER_ID
  ).length, 1);
});

test("Business quick replies are encrypted and can be sent only as a reply to the selected customer message", async () => {
  const db = new BusinessD1();
  const env = environment(db);
  await registerConnection(env, { can_read_messages: true, can_reply: true });
  const calls = [];
  const replies = [];
  const deps = dependencies(connection({ can_read_messages: true, can_reply: true }), calls, replies);
  const saved = await handleNativeTelegramUpdate(
    env,
    ownerUpdate("/bizquick add thanks | از پیام شما سپاسگزاریم."),
    deps,
  );
  assert.equal(saved.status, "business_quick_reply_saved");
  const row = db.quickReplies.get("owner:thanks");
  assert.ok(row);
  assert.notEqual(row.text_ciphertext, "از پیام شما سپاسگزاریم.");

  const ownerBusinessUpdate = {
    update_id: 401,
    business_message: {
      business_connection_id: "business-connection-1",
      message_id: 700,
      chat: { id: CUSTOMER_ID, type: "private" },
      from: { id: OWNER_ID },
      is_from_business_account: true,
      text: "/bizquick thanks",
      reply_to_message: {
        message_id: 501,
        chat: { id: CUSTOMER_ID, type: "private" },
        from: { id: CUSTOMER_ID, is_bot: false },
        text: "سلام",
      },
    },
  };
  const sent = await handleNativeBusinessUpdate(env, ownerBusinessUpdate, deps);
  assert.equal(sent.status, "business_quick_reply_sent");
  const customerReply = calls.find((call) =>
    call.method === "sendMessage" &&
    call.params.business_connection_id === "business-connection-1"
  );
  assert.equal(customerReply.params.text, "از پیام شما سپاسگزاریم.");
  assert.equal(customerReply.params.reply_parameters.message_id, 501);
});

test("Business read mode marks only incoming messages read when explicitly enabled", async () => {
  const db = new BusinessD1();
  const env = environment(db);
  await registerConnection(env, { can_read_messages: true, can_reply: false });
  const calls = [];
  const deps = dependencies(connection({ can_read_messages: true, can_reply: false }), calls);
  const enabled = await handleNativeTelegramUpdate(env, ownerUpdate("/bizreadmode on"), deps);
  assert.equal(enabled.status, "business_read_mode_enabled");
  assert.equal(db.preferences.auto_read_enabled, 1);

  const result = await handleNativeBusinessUpdate(env, customerUpdate({}, 501), deps);
  assert.equal(result.status, "business_auto_reply_disabled");
  const reads = calls.filter((call) => call.method === "readBusinessMessage");
  assert.equal(reads.length, 1);
  assert.equal(reads[0].params.chat_id, CUSTOMER_ID);
  assert.equal(reads[0].params.message_id, 501);
});

test("Business reply commands can mark a replied message read or re-send an existing sticker", async () => {
  const db = new BusinessD1();
  const env = environment(db);
  await registerConnection(env, { can_read_messages: true, can_reply: true });
  const calls = [];
  const deps = dependencies(connection({ can_read_messages: true, can_reply: true }), calls);

  const commandUpdate = (text, replyTarget) => ({
    update_id: 601,
    business_message: {
      business_connection_id: "business-connection-1",
      message_id: 702,
      chat: { id: CUSTOMER_ID, type: "private" },
      from: { id: OWNER_ID },
      is_from_business_account: true,
      text,
      reply_to_message: {
        message_id: 501,
        chat: { id: CUSTOMER_ID, type: "private" },
        from: { id: CUSTOMER_ID, is_bot: false },
        ...replyTarget,
      },
    },
  });

  const read = await handleNativeBusinessUpdate(env, commandUpdate("/bizread", { text: "سلام" }), deps);
  assert.equal(read.status, "business_message_marked_read");
  assert.ok(calls.some((call) =>
    call.method === "readBusinessMessage" &&
    call.params.business_connection_id === "business-connection-1" &&
    call.params.message_id === 501
  ));

  const sticker = await handleNativeBusinessUpdate(env, commandUpdate("/bizsticker", {
    sticker: { file_id: "existing-sticker-file-id" },
  }), deps);
  assert.equal(sticker.status, "business_sticker_resent");
  assert.ok(calls.some((call) =>
    call.method === "sendSticker" &&
    call.params.sticker === "existing-sticker-file-id" &&
    call.params.business_connection_id === "business-connection-1"
  ));
});

test("Business AI suggestion callback rejects a non-owner and never leaks customer drafts", async () => {
  const db = new BusinessD1();
  const env = environment(db);
  const calls = [];
  const deps = dependencies(connection({ can_read_messages: true, can_reply: true }), calls);
  const handled = await handleNativeBusinessCallback(env, {
    callback_query: {
      id: "callback-business-foreign",
      from: { id: CUSTOMER_ID },
      message: { chat: { id: CUSTOMER_ID, type: "private" } },
      data: "bizr:0123456789ab:0",
    },
  }, deps);
  assert.equal(handled, true);
  assert.ok(calls.some((call) => call.method === "answerCallbackQuery"));
  assert.equal(calls.some((call) => call.method === "sendMessage" && call.params.business_connection_id), false);
});


test("Business summary and translation actions return private owner-only results without replying to customers", async () => {
  const db = new BusinessD1();
  const env = environment(db);
  await registerConnection(env, { can_read_messages: true, can_reply: true });
  const calls = [];
  const outputs = [];
  const runAI = async (_env, _model, input) => {
    const prompt = input.messages[1].content;
    assert.match(prompt, /customer_message/);
    if (prompt.includes("Translate")) return "Hello, could you please share the delivery options?";
    return "• مشتری درباره روش‌های ارسال پرسیده است.\n• هنوز مقصد یا زمان مشخصی ارائه نشده است.";
  };
  const deps = dependencies(
    connection({ can_read_messages: true, can_reply: true }),
    calls,
    outputs,
    runAI,
  );

  const replyToCustomer = (text, updateId) => ({
    update_id: updateId,
    business_message: {
      business_connection_id: "business-connection-1",
      message_id: 800 + updateId,
      chat: { id: CUSTOMER_ID, type: "private" },
      from: { id: OWNER_ID },
      is_from_business_account: true,
      text,
      reply_to_message: {
        message_id: 501,
        chat: { id: CUSTOMER_ID, type: "private" },
        from: { id: CUSTOMER_ID, is_bot: false },
        text: "سلام، لطفاً گزینه‌های ارسال سفارش را توضیح می‌دهید؟",
      },
    },
  });

  const translated = await handleNativeBusinessUpdate(env, replyToCustomer("/biztranslate English", 701), deps);
  assert.equal(translated.status, "business_message_translated");
  const summarized = await handleNativeBusinessUpdate(env, replyToCustomer("/bizsummarize", 702), deps);
  assert.equal(summarized.status, "business_message_summarized");

  const ownerOutputs = calls.filter((call) =>
    call.method === "sendMessage" && call.params.chat_id === OWNER_ID
  );
  assert.equal(ownerOutputs.length, 2);
  assert.match(ownerOutputs[0].params.text, /Hello, could you please share the delivery options/);
  assert.match(ownerOutputs[1].params.text, /مشتری درباره روش‌های ارسال پرسیده است/);
  assert.equal(calls.some((call) =>
    call.method === "sendMessage" &&
    call.params.business_connection_id === "business-connection-1" &&
    call.params.chat_id === CUSTOMER_ID
  ), false);
});


test("Business emergency pause disables every automation without deleting connections or quick replies", async () => {
  const db = new BusinessD1();
  const env = environment(db);
  db.preferences = {
    owner_scope: "owner",
    enabled: 1,
    reply_ciphertext: "encrypted-away-message",
    cooldown_seconds: 14400,
    ai_suggestions_enabled: 1,
    auto_read_enabled: 1,
    updated_at: 100,
  };
  db.autonomyPreferences = {
    owner_scope: "owner",
    autonomy_level: "all",
    style_learning_enabled: 1,
    updated_at: 100,
  };
  db.connections.set("business-connection-1", {
    connection_id: "business-connection-1",
    business_user_id: OWNER_ID,
    user_chat_id: OWNER_ID,
    connected_at: 1_800_000_000,
    updated_at: 1_800_000_000,
    last_update_id: 50,
    is_enabled: 1,
    rights_json: JSON.stringify({ can_read_messages: true, can_reply: true }),
  });
  db.quickReplies.set("owner:thanks", {
    owner_scope: "owner",
    shortcut_key: "thanks",
    text_ciphertext: "encrypted-quick-reply",
    created_at: 100,
    updated_at: 100,
  });
  const replies = [];
  const result = await handleNativeTelegramUpdate(
    env,
    ownerUpdate("/bizpause"),
    {
      now: () => NOW,
      sendMessage: async (_env, _chatId, text) => replies.push(text),
    },
  );

  assert.equal(result.status, "business_automation_paused");
  assert.equal(db.preferences.enabled, 0);
  assert.equal(db.preferences.ai_suggestions_enabled, 0);
  assert.equal(db.preferences.auto_read_enabled, 0);
  assert.equal(db.autonomyPreferences.autonomy_level, "off");
  assert.equal(db.autonomyPreferences.style_learning_enabled, 1);
  assert.equal(db.preferences.reply_ciphertext, "encrypted-away-message");
  assert.equal(db.connections.size, 1);
  assert.equal(db.quickReplies.size, 1);
  assert.match(replies[0], /توقف اضطراری انجام شد/);
});


test("Business AI autonomy sends only the answer and preserves encrypted per-contact memory and idempotent audit", async () => {
  const db = new BusinessD1();
  const env = environment(db);
  await registerConnection(env, { can_read_messages: true, can_reply: true });
  const calls = [];
  const observedPrompts = [];
  const runAI = async (_env, _model, input) => {
    observedPrompts.push(JSON.parse(input.messages[1].content));
    return JSON.stringify({
      importance: "normal",
      escalate: false,
      reason: "routine_request",
      reply: "سلام، لطفاً جزئیات بیشتری بفرمایید تا راهنمایی‌تان کنیم.",
    });
  };
  const deps = dependencies(
    connection({ can_read_messages: true, can_reply: true }),
    calls,
    [],
    runAI,
  );

  const enabled = await handleNativeTelegramUpdate(env, ownerUpdate("/bizautonomy all", 801), deps);
  assert.equal(enabled.status, "business_autonomy_updated");
  assert.equal(db.autonomyPreferences.autonomy_level, "all");

  const first = await handleNativeBusinessUpdate(env, customerUpdate({}, 802), deps);
  assert.equal(first.status, "business_autonomy_reply_sent");

  const customerSends = calls.filter((call) =>
    call.method === "sendMessage" &&
    call.params.business_connection_id === "business-connection-1" &&
    call.params.chat_id === CUSTOMER_ID
  );
  assert.equal(customerSends.length, 1);
  assert.equal(customerSends[0].params.text, "سلام، لطفاً جزئیات بیشتری بفرمایید تا راهنمایی‌تان کنیم.");
  assert.match(customerSends[0].params.reply_parameters.message_id.toString(), /^501$/);
  assert.equal(db.customerSessions.size, 1);
  const storedSession = [...db.customerSessions.values()][0];
  assert.notEqual(storedSession.context_ciphertext, "این متن نباید ذخیره یا وارد حافظه شود.");
  assert.equal(storedSession.disclosure_sent, 0);
  assert.equal(JSON.stringify(storedSession).includes(String(CUSTOMER_ID)), false);
  assert.equal([...db.automationLogs.values()][0].outcome, "sent");

  const duplicate = await handleNativeBusinessUpdate(env, customerUpdate({}, 802), deps);
  assert.equal(duplicate.status, "business_autonomy_duplicate");
  assert.equal(calls.filter((call) =>
    call.method === "sendMessage" &&
    call.params.business_connection_id === "business-connection-1" &&
    call.params.chat_id === CUSTOMER_ID
  ).length, 1);

  const otherCustomer = CUSTOMER_ID + 1;
  const second = await handleNativeBusinessUpdate(env, customerUpdate({
    chat: { id: otherCustomer, type: "private" },
    from: { id: otherCustomer, is_bot: false },
    message_id: 601,
  }, 803), deps);
  assert.equal(second.status, "business_autonomy_reply_sent");
  assert.equal(db.customerSessions.size, 2);
  assert.notEqual(
    [...db.customerSessions.values()][0].customer_chat_hash,
    [...db.customerSessions.values()][1].customer_chat_hash,
  );
  assert.equal(observedPrompts.length, 2);
  assert.deepEqual(observedPrompts[1].recent_conversation, [{ role: "customer", text: "این متن نباید ذخیره یا وارد حافظه شود.", at: Math.floor(NOW / 1000) }]);
});

test("Business AI autonomy respects blocklist and allowlist policy before model invocation", async () => {
  const db = new BusinessD1();
  const env = environment(db);
  await registerConnection(env, { can_read_messages: true, can_reply: true });
  const calls = [];
  let modelCalls = 0;
  const runAI = async () => {
    modelCalls += 1;
    return JSON.stringify({
      importance: "normal",
      escalate: false,
      reason: "routine",
      reply: "سلام، چطور می‌توانیم کمک کنیم؟",
    });
  };
  const deps = dependencies(
    connection({ can_read_messages: true, can_reply: true }),
    calls,
    [],
    runAI,
  );

  await handleNativeTelegramUpdate(env, ownerUpdate("/bizautonomy all", 811), deps);
  const blockCommand = {
    update_id: 812,
    business_message: {
      business_connection_id: "business-connection-1",
      message_id: 701,
      chat: { id: CUSTOMER_ID, type: "private" },
      from: { id: OWNER_ID },
      is_from_business_account: true,
      text: "/bizcontact block",
      reply_to_message: {
        message_id: 501,
        chat: { id: CUSTOMER_ID, type: "private" },
        from: { id: CUSTOMER_ID, is_bot: false },
        text: "پیام مشتری",
      },
    },
  };
  const blocked = await handleNativeBusinessUpdate(env, blockCommand, deps);
  assert.equal(blocked.status, "business_contact_policy_updated");
  const noReply = await handleNativeBusinessUpdate(env, customerUpdate({}, 813), deps);
  assert.equal(noReply.status, "business_contact_blocked");
  assert.equal(modelCalls, 0);

  await handleNativeTelegramUpdate(env, ownerUpdate("/bizautonomy allowlist", 814), deps);
  const otherUnlistedCustomer = CUSTOMER_ID + 9;
  const notAllowed = await handleNativeBusinessUpdate(env, customerUpdate({
    chat: { id: otherUnlistedCustomer, type: "private" },
    from: { id: otherUnlistedCustomer, is_bot: false },
    message_id: 702,
  }, 815), deps);
  assert.equal(notAllowed.status, "business_contact_not_allowlisted");
  assert.equal(modelCalls, 0);

  const allowCommand = {
    ...blockCommand,
    update_id: 816,
    business_message: {
      ...blockCommand.business_message,
      message_id: 702,
      text: "/bizcontact allow",
    },
  };
  const allowed = await handleNativeBusinessUpdate(env, allowCommand, deps);
  assert.equal(allowed.status, "business_contact_policy_updated");
  const replied = await handleNativeBusinessUpdate(env, customerUpdate({}, 817), deps);
  assert.equal(replied.status, "business_autonomy_reply_sent");
  assert.equal(modelCalls, 1);
});

test("Business AI autonomy escalates important messages and never sends an automatic customer reply", async () => {
  const db = new BusinessD1();
  const env = environment(db);
  await registerConnection(env, { can_read_messages: true, can_reply: true });
  const calls = [];
  const deps = dependencies(
    connection({ can_read_messages: true, can_reply: true }),
    calls,
    [],
    async () => JSON.stringify({
      importance: "urgent",
      escalate: true,
      reason: "payment_dispute_requires_owner",
      reply: "",
    }),
  );
  await handleNativeTelegramUpdate(env, ownerUpdate("/bizautonomy all", 821), deps);
  const result = await handleNativeBusinessUpdate(env, customerUpdate({}, 822), deps);
  assert.equal(result.status, "business_message_escalated");
  assert.equal(result.importance, "urgent");
  assert.equal(calls.some((call) =>
    call.method === "sendMessage" &&
    call.params.business_connection_id === "business-connection-1" &&
    call.params.chat_id === CUSTOMER_ID
  ), false);
  assert.ok(calls.some((call) =>
    call.method === "sendMessage" &&
    call.params.chat_id === OWNER_ID &&
    !call.params.business_connection_id
  ));
  assert.equal([...db.automationLogs.values()][0].outcome, "escalated");
});

test("Business deterministic sensitive-topic gate escalates before model inference", async () => {
  const db = new BusinessD1();
  const env = environment(db);
  await registerConnection(env, { can_read_messages: true, can_reply: true });
  const calls = [];
  let modelCalls = 0;
  const deps = dependencies(
    connection({ can_read_messages: true, can_reply: true }),
    calls,
    [],
    async () => {
      modelCalls += 1;
      return JSON.stringify({
        importance: "normal",
        escalate: false,
        reason: "routine",
        reply: "پاسخ خودکار",
      });
    },
  );
  await handleNativeTelegramUpdate(env, ownerUpdate("/bizautonomy all", 826), deps);
  const result = await handleNativeBusinessUpdate(env, customerUpdate({
    text: "پرداخت ناموفق بوده؛ لطفاً مبلغ واریزشده را بررسی کنید.",
  }, 827), deps);
  assert.equal(result.status, "business_message_escalated");
  assert.equal(result.importance, "important");
  assert.equal(modelCalls, 0);
  assert.equal([...db.automationLogs.values()][0].reason_code, "deterministic_sensitive_topic");
  assert.equal(calls.some((call) =>
    call.method === "sendMessage" &&
    call.params.business_connection_id === "business-connection-1" &&
    call.params.chat_id === CUSTOMER_ID
  ), false);
  assert.ok(calls.some((call) =>
    call.method === "sendMessage" &&
    call.params.chat_id === OWNER_ID &&
    !call.params.business_connection_id
  ));
});

test("Business AI autonomy escalates unconfigured business facts such as opening hours before model inference", async () => {
  const db = new BusinessD1();
  const env = environment(db);
  await registerConnection(env, { can_read_messages: true, can_reply: true });
  const calls = [];
  let modelCalls = 0;
  const deps = dependencies(
    connection({ can_read_messages: true, can_reply: true }),
    calls,
    [],
    async () => {
      modelCalls += 1;
      return JSON.stringify({
        importance: "normal",
        escalate: false,
        reason: "routine",
        reply: "ساعات کاری ما از ۹ تا ۱۷ است.",
      });
    },
  );

  await handleNativeTelegramUpdate(env, ownerUpdate("/bizautonomy all", 828), deps);
  const result = await handleNativeBusinessUpdate(env, customerUpdate({
    text: "سلام، ساعات کاری و زمان پاسخ‌گویی شما چیست؟",
  }, 829), deps);

  assert.equal(result.status, "business_message_escalated");
  assert.equal(modelCalls, 0);
  assert.equal([...db.automationLogs.values()][0].outcome, "escalated");
  assert.equal([...db.automationLogs.values()][0].reason_code, "business_fact_requires_owner");
  assert.equal(calls.some((call) =>
    call.method === "sendMessage" &&
    call.params.business_connection_id === "business-connection-1" &&
    call.params.chat_id === CUSTOMER_ID
  ), false);
  assert.ok(calls.some((call) =>
    call.method === "sendMessage" &&
    call.params.chat_id === OWNER_ID &&
    !call.params.business_connection_id &&
    /اطلاعات تأییدشده درباره کسب‌وکار/.test(call.params.text)
  ));
});

test("Business writing style samples are owner-supplied, encrypted and independently switchable", async () => {
  const db = new BusinessD1();
  const env = environment(db);
  const calls = [];
  const deps = dependencies(
    connection({ can_read_messages: true, can_reply: true }),
    calls,
  );
  const added = await handleNativeTelegramUpdate(
    env,
    ownerUpdate("/bizstyle add سلام، ممنون از پیام شما. خوشحال می‌شویم راهنمایی کنیم.", 831),
    deps,
  );
  assert.equal(added.status, "business_style_sample_saved");
  assert.equal(db.autonomyPreferences.style_learning_enabled, 1);
  assert.equal(db.styleExamples.size, 1);
  const stored = [...db.styleExamples.values()][0];
  assert.notEqual(stored.sample_ciphertext, "سلام، ممنون از پیام شما. خوشحال می‌شویم راهنمایی کنیم.");
  const disabled = await handleNativeTelegramUpdate(env, ownerUpdate("/bizstyle off", 832), deps);
  assert.equal(disabled.status, "business_style_disabled");
  assert.equal(db.autonomyPreferences.style_learning_enabled, 0);
  assert.equal(db.styleExamples.size, 1);
});

test("Business autonomy report exposes outcomes without customer identifiers or message text", async () => {
  const db = new BusinessD1();
  const env = environment(db);
  db.automationLogs.set(840, {
    update_id: 840,
    outcome: "sent",
    reason_code: "automatic_ai_reply_sent",
    created_at: Math.floor(NOW / 1000),
    expires_at: Math.floor(NOW / 1000) + 3600,
  });
  const replies = [];
  const result = await handleNativeTelegramUpdate(env, ownerUpdate("/bizreport", 841), {
    sendMessage: async (_env, _chatId, text) => replies.push(text),
  });
  assert.equal(result.status, "business_report_ready");
  assert.match(replies[0], /پاسخ خودکار ارسال‌شده: 1/);
  assert.doesNotMatch(replies[0], new RegExp(String(CUSTOMER_ID)));
  assert.doesNotMatch(replies[0], /این متن نباید ذخیره/);
});


test("Business AI autonomy uses a JSON-Mode model and accepts Workers AI structured response objects", async () => {
  const db = new BusinessD1();
  const env = environment(db);
  // A retired general-chat binding and retired allowlist entries must not
  // override the active JSON-Mode fallback.
  env.AI_MODEL = "@cf/meta/llama-3.2-3b-instruct";
  env.AI_ALLOWED_MODELS = [
    "@cf/meta/llama-3.2-3b-instruct",
    "@cf/meta/llama-3.1-8b-instruct",
  ].join(",");
  await registerConnection(env, { can_read_messages: true, can_reply: true });
  const calls = [];
  let modelUsed = "";
  const deps = dependencies(
    connection({ can_read_messages: true, can_reply: true }),
    calls,
    [],
    async (_env, model, input) => {
      modelUsed = model;
      assert.equal(model, "@cf/meta/llama-3.1-8b-instruct-fast");
      assert.deepEqual(input.response_format, {
        type: "json_schema",
        json_schema: {
          type: "object",
          properties: {
            importance: { type: "string", enum: ["normal", "important", "urgent"] },
            escalate: { type: "boolean" },
            reason: { type: "string" },
            reply: { type: "string" },
          },
          required: ["importance", "escalate", "reason", "reply"],
          additionalProperties: false,
        },
      });
      return {
        response: {
          importance: "normal",
          escalate: false,
          reason: "routine_request",
          reply: "سلام، چطور می‌توانیم راهنمایی‌تان کنیم؟",
        },
      };
    },
  );

  await handleNativeTelegramUpdate(env, ownerUpdate("/bizautonomy all", 850), deps);
  const result = await handleNativeBusinessUpdate(env, customerUpdate({}, 851), deps);
  assert.equal(result.status, "business_autonomy_reply_sent");
  assert.equal(modelUsed, "@cf/meta/llama-3.1-8b-instruct-fast");
  const customerSend = calls.find((call) =>
    call.method === "sendMessage" &&
    call.params.business_connection_id === "business-connection-1" &&
    call.params.chat_id === CUSTOMER_ID
  );
  assert.ok(customerSend);
  assert.match(customerSend.params.text, /سلام، چطور می‌توانیم راهنمایی‌تان کنیم؟/);
  assert.equal([...db.automationLogs.values()][0].outcome, "sent");
});

test("Business AI autonomy records a safe diagnostic code and notifies the owner when inference throws", async () => {
  const db = new BusinessD1();
  const env = environment(db);
  await registerConnection(env, { can_read_messages: true, can_reply: true });
  const calls = [];
  const ownerReplies = [];
  const deps = dependencies(
    connection({ can_read_messages: true, can_reply: true }),
    calls,
    ownerReplies,
    async () => {
      throw new Error("Workers AI capacity temporarily exceeded");
    },
  );

  await handleNativeTelegramUpdate(env, ownerUpdate("/bizautonomy all", 860), deps);
  const result = await handleNativeBusinessUpdate(env, customerUpdate({}, 861), deps);

  assert.equal(result.status, "business_autonomy_failed");
  assert.equal(result.reasonCode, "workers_ai_capacity_or_rate_limit");
  assert.equal(result.stage, "model_generation");
  assert.equal([...db.automationLogs.values()][0].reason_code, "workers_ai_capacity_or_rate_limit");
  assert.equal([...db.automationLogs.values()][0].model_id, "@cf/meta/llama-3.1-8b-instruct-fast");
  assert.ok(calls.some((call) =>
    call.method === "sendMessage" &&
    call.params.chat_id === OWNER_ID &&
    /کد تشخیصی: workers_ai_capacity_or_rate_limit/.test(call.params.text)
  ));
  assert.equal(calls.some((call) =>
    call.method === "sendMessage" &&
    call.params.business_connection_id === "business-connection-1" &&
    call.params.chat_id === CUSTOMER_ID
  ), false);
});


test("Business AI binding probe uses synthetic input and never sends to a customer", async () => {
  const db = new BusinessD1();
  const env = environment(db);
  const calls = [];
  const ownerReplies = [];
  env.AI = {
    run: async (model, input) => {
      assert.equal(model, "@cf/meta/llama-3.1-8b-instruct-fast");
      assert.equal(input.max_tokens, 800);
      assert.equal(input.response_format.type, "json_schema");
      assert.match(input.messages[1].content, /synthetic|routine greeting/i);
      return {
        response: {
          importance: "normal",
          escalate: false,
          reason: "routine_synthetic_test",
          reply: "Hello. How can I help?",
        },
      };
    },
  };
  const deps = dependencies(
    connection({ can_read_messages: true, can_reply: true }),
    calls,
    ownerReplies,
  );

  const result = await handleNativeTelegramUpdate(env, ownerUpdate("/biztestai", 870), deps);

  assert.equal(result.status, "business_ai_binding_test_passed");
  assert.equal(ownerReplies.length, 1);
  assert.match(ownerReplies[0], /آزمون مستقیم Workers AI Binding موفق بود/);
  assert.equal(calls.some((call) =>
    call.method === "sendMessage" &&
    call.params.business_connection_id === "business-connection-1"
  ), false);
});

test("Business AI binding probe retries JSON Object mode only after a schema validation rejection", async () => {
  const db = new BusinessD1();
  const env = environment(db);
  const ownerReplies = [];
  const formats = [];
  env.AI = {
    run: async (_model, input) => {
      formats.push(input.response_format.type);
      if (formats.length === 1) {
        const error = new Error("unsupported response_format schema");
        error.status = 400;
        throw error;
      }
      return {
        response: {
          importance: "normal",
          escalate: false,
          reason: "routine_synthetic_test",
          reply: "Hello.",
        },
      };
    },
  };
  const deps = dependencies(
    connection({ can_read_messages: true, can_reply: true }),
    [],
    ownerReplies,
  );

  const result = await handleNativeTelegramUpdate(env, ownerUpdate("/biztestai", 871), deps);

  assert.equal(result.status, "business_ai_binding_test_passed");
  assert.deepEqual(formats, ["json_schema", "json_object"]);
  assert.match(ownerReplies[0], /آزمون مستقیم Workers AI Binding موفق بود/);
});

test("Business AI binding probe reports provider status without exposing raw provider errors", async () => {
  const db = new BusinessD1();
  const env = environment(db);
  const ownerReplies = [];
  env.AI = {
    run: async () => {
      const error = new Error("provider internal detail must not be sent");
      error.status = 503;
      throw error;
    },
  };
  const deps = dependencies(
    connection({ can_read_messages: true, can_reply: true }),
    [],
    ownerReplies,
  );

  const result = await handleNativeTelegramUpdate(env, ownerUpdate("/biztestai", 872), deps);

  assert.equal(result.status, "business_ai_binding_test_failed");
  assert.equal(result.reasonCode, "workers_ai_provider_error");
  assert.match(ownerReplies[0], /کد تشخیصی: workers_ai_provider_error/);
  assert.doesNotMatch(ownerReplies[0], /provider internal detail/);
});


test("Business AI autonomy records a safe HTTP status code when inference fails", async () => {
  const db = new BusinessD1();
  const env = environment(db);
  await registerConnection(env, { can_read_messages: true, can_reply: true });
  const calls = [];
  const ownerReplies = [];
  const aiError = Object.assign(new Error("Workers AI model request failed"), { status: 503 });
  const deps = dependencies(
    connection({ can_read_messages: true, can_reply: true }),
    calls,
    ownerReplies,
    async () => { throw aiError; },
  );

  await handleNativeTelegramUpdate(env, ownerUpdate("/bizautonomy all", 880), deps);
  const result = await handleNativeBusinessUpdate(env, customerUpdate({}, 881), deps);

  assert.equal(result.status, "business_autonomy_failed");
  assert.equal(result.reasonCode, "workers_ai_http_503");
  assert.equal([...db.automationLogs.values()][0].reason_code, "workers_ai_http_503");
  assert.ok(calls.some((call) =>
    call.method === "sendMessage" &&
    call.params.chat_id === OWNER_ID &&
    /کد تشخیصی: workers_ai_http_503/.test(call.params.text)
  ));
  assert.equal(calls.some((call) =>
    call.method === "sendMessage" &&
    call.params.business_connection_id === "business-connection-1" &&
    call.params.chat_id === CUSTOMER_ID
  ), false);
});

test("unified Self center is owner-only, read-only, and clearly separates Business from the future local account adapter", async () => {
  const db = new BusinessD1();
  const env = environment(db);
  await registerConnection(env, { can_read_messages: true, can_reply: true });
  const ownerReplies = [];
  const deps = dependencies(
    connection({ can_read_messages: true, can_reply: true }),
    [],
    ownerReplies,
  );

  const result = await handleNativeTelegramUpdate(env, ownerUpdate("/self", 880), deps);

  assert.equal(result.status, "self_center_shown");
  assert.equal(result.activeConnections, 1);
  assert.equal(result.autonomyLevel, "off");
  assert.match(ownerReplies[0], /مرکز یکپارچه Telegram Self/);
  assert.match(ownerReplies[0], /اتصال‌های فعال در آخرین وضعیت ثبت‌شده: 1/);
  assert.match(ownerReplies[0], /هیچ نشست MTProto ذخیره یا اجرا نمی‌شود/);
  assert.match(ownerReplies[0], /فقط وضعیت را می‌خواند/);
  assert.equal(db.autonomyPreferences, null);
  assert.equal(db.preferences, null);
});

test("unified Self center rejects non-owner commands", async () => {
  const env = environment(new BusinessD1());
  const ownerReplies = [];
  const deps = dependencies(connection(), [], ownerReplies);

  const result = await handleNativeTelegramUpdate(
    env,
    ownerUpdate("/self", 881, CUSTOMER_ID),
    deps,
  );

  assert.equal(result.status, "owner_only");
  assert.equal(ownerReplies.length, 1);
  assert.match(ownerReplies[0], /فقط برای مالک ربات/);
});

test("unified Self center rejects owner commands sent in a group", async () => {
  const env = environment(new BusinessD1());
  const ownerReplies = [];
  const deps = dependencies(connection(), [], ownerReplies);
  const update = ownerUpdate("/self", 882);
  update.message.chat = { id: -1001234567890, type: "supergroup" };

  const result = await handleNativeTelegramUpdate(env, update, deps);

  // Group messages are rejected by authorizeNativeMessage before command
  // dispatch. Keep the private Self status page silent in group chats.
  assert.equal(result.status, "ignored");
  assert.equal(ownerReplies.length, 0);
});



test("Business AI extracts an HTTP status embedded in a safe provider error message", async () => {
  const db = new BusinessD1();
  const env = environment(db);
  await registerConnection(env, { can_read_messages: true, can_reply: true });
  const calls = [];
  const ownerReplies = [];
  const deps = dependencies(
    connection({ can_read_messages: true, can_reply: true }),
    calls,
    ownerReplies,
    async () => {
      throw new Error("Workers AI inference failed with HTTP status 503");
    },
  );

  await handleNativeTelegramUpdate(env, ownerUpdate("/bizautonomy all", 890), deps);
  const result = await handleNativeBusinessUpdate(env, customerUpdate({}, 891), deps);

  assert.equal(result.status, "business_autonomy_failed");
  assert.equal(result.reasonCode, "workers_ai_http_503");
  assert.equal(result.stage, "model_generation");
  assert.equal([...db.automationLogs.values()][0].reason_code, "workers_ai_http_503");
  assert.ok(calls.some((call) =>
    call.method === "sendMessage" &&
    call.params.chat_id === OWNER_ID &&
    /کد تشخیصی: workers_ai_http_503/.test(call.params.text)
  ));
  assert.equal(calls.some((call) =>
    call.method === "sendMessage" &&
    call.params.business_connection_id === "business-connection-1" &&
    call.params.chat_id === CUSTOMER_ID
  ), false);
});
