import assert from "node:assert/strict";
import test from "node:test";

import {
  authorizeNativeInlineQuery,
  authorizeNativeWidgetQuery,
  authorizeNativeGuestMessage,
  authorizeNativeStoppedGeneration,
  authorizeNativeSharedWidgetQuery,
  authorizeNativeOwnerInviteAccess,
  authorizeNativeMessage,
  checkNativeSchema,
  buildAiMessages,
  decryptConversationPayload,
  encryptConversationPayload,
  sendNativeEphemeralMedia,
  editNativeEphemeralMessageText,
  editNativeEphemeralMessageMedia,
  editNativeEphemeralMessageCaption,
  editNativeEphemeralMessageReplyMarkup,
  deleteNativeEphemeralMessage,
  editNativeInlineMessageReplyMarkup,
  editNativeWidgetData,
  handleNativeTelegramCallback,
  handleNativeTelegramUpdate,
  parseNativeCommand,
  parseNativePollCommand,
} from "../src/native.js";
import { buildDashboardWidgetHtml, buildProfileRichHtml, buildStatsRichHtml } from "../src/telegram_presentation.js";

const OWNER_ID = 123456789;
const CHAT_ID = 123456789;
const KEY = Buffer.alloc(32, 7).toString("base64url");

function update(text, overrides = {}) {
  return {
    update_id: 501,
    message: {
      text,
      from: { id: OWNER_ID },
      chat: { id: CHAT_ID, type: "private" },
      ...overrides,
    },
  };
}

class MemoryD1 {
  constructor() {
    this.messages = [];
    this.publicMessages = [];
    this.historyPrefs = new Map();
    this.rates = new Map();
    this.generations = new Map();
    this.conversationReads = 0;
    this.sharedWidgets = new Map();
    this.viewerStates = new Map();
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
        if (
          sql.startsWith("SELECT message_thread_id FROM native_") ||
          sql.startsWith("SELECT confirmation_id FROM native_topic_delete_confirmations") ||
          sql.startsWith("SELECT draft_id FROM native_generation_controls") ||
          sql.startsWith("SELECT update_id FROM native_bot_invite_audit") ||
          sql.startsWith("SELECT update_id, state, lease_until, processed_at FROM native_processed_updates") ||
          sql.startsWith("SELECT widget_id, revision, pending_revision FROM native_shared_widgets") ||
          sql.startsWith("SELECT target_key, viewer_scope, sync_status FROM native_widget_viewer_state") ||
          sql.startsWith("SELECT chat_id, enabled, retention_days FROM native_group_intel_settings") ||
          sql.startsWith("SELECT chat_id, participant_key, consent FROM native_group_intel_consents") ||
          sql.startsWith("SELECT chat_id, source_key, target_key, interaction_count FROM native_group_intel_edges") ||
          sql.startsWith("SELECT day_utc, category, event_count, updated_at FROM native_usage_daily_aggregates")
        ) return { results: [] };
        if (sql.startsWith("SELECT widget_id, revision, status, cache_time, updated_at FROM native_shared_widgets")) {
          return { results: [...db.sharedWidgets.values()].map(row => ({
            widget_id: row.widget_id, revision: row.revision, status: row.status,
            cache_time: row.cache_time, updated_at: row.updated_at,
          })) };
        }
        if (sql.includes("FROM native_public_conversation_messages")) {
          const [scope] = this.values;
          const topicId = this.values.length === 3 ? this.values[1] : 0;
          const limit = this.values.length === 3 ? this.values[2] : this.values[1];
          return {
            results: db.publicMessages
              .filter((item) => item.user_scope === scope && (item.message_thread_id ?? 0) === topicId)
              .sort((a, b) => b.created_at - a.created_at)
              .slice(0, limit)
              .map(({ role, payload_ciphertext, created_at }) => ({ role, payload_ciphertext, created_at })),
          };
        }
        if (sql.includes("FROM native_conversation_messages")) {
          db.conversationReads += 1;
          const [scope] = this.values;
          const topicId = this.values.length === 3 ? this.values[1] : 0;
          const limit = this.values.length === 3 ? this.values[2] : this.values[1];
          return {
            results: db.messages
              .filter((item) => item.owner_scope === scope && (item.message_thread_id ?? 0) === topicId)
              .sort((a, b) => b.created_at - a.created_at)
              .slice(0, limit)
              .map(({ role, payload_ciphertext, created_at }) => ({ role, payload_ciphertext, created_at })),
          };
        }
        throw new Error("unexpected query");
      },
      async first() {
        if (sql.includes("SELECT widget_id, schema_version, revision, public_data")) {
          return db.sharedWidgets.get(this.values[0]) || null;
        }
        if (sql.includes("SELECT pending_revision, pending_public_data")) {
          const row = db.sharedWidgets.get(this.values[0]);
          return row && row.lease_token === this.values[1] && row.status === "sync_pending"
            ? { pending_revision: row.pending_revision, pending_public_data: row.pending_public_data, cache_time: row.cache_time }
            : null;
        }
        if (sql.includes("UPDATE native_shared_widgets SET revision = pending_revision")) {
          const [now, updatedAt, widgetId, leaseToken, pendingRevision] = this.values;
          const row = db.sharedWidgets.get(widgetId);
          if (!row || row.lease_token !== leaseToken || row.pending_revision !== pendingRevision) return null;
          Object.assign(row, {
            revision: row.pending_revision, public_data: row.pending_public_data,
            pending_revision: null, pending_public_data: null, status: "active",
            lease_token: null, lease_until: 0, last_error: null,
            last_edit_at: now, updated_at: updatedAt,
          });
          return { revision: row.revision };
        }
        if (sql.includes("UPDATE native_shared_widgets SET lease_token = ?, lease_until = ?, pending_revision")) {
          const [leaseToken, leaseUntil, pendingRevision, pendingData, widgetId, expectedRevision, now] = this.values;
          const row = db.sharedWidgets.get(widgetId);
          if (!row || row.revision !== expectedRevision || row.status !== "active" || row.lease_until > now) return null;
          Object.assign(row, {
            lease_token: leaseToken, lease_until: leaseUntil,
            pending_revision: pendingRevision, pending_public_data: pendingData,
            status: "sync_pending", last_error: null,
          });
          return { widget_id: widgetId };
        }
        if (sql.includes("UPDATE native_shared_widgets SET lease_token = ?, lease_until = ?")) {
          const [leaseToken, leaseUntil, widgetId, now] = this.values;
          const row = db.sharedWidgets.get(widgetId);
          if (!row || row.status !== "sync_pending" || row.lease_until > now) return null;
          row.lease_token = leaseToken; row.lease_until = leaseUntil;
          return { widget_id: widgetId };
        }
        if (sql.includes("UPDATE native_shared_widgets SET status = ?")) {
          const [status, updatedAt, widgetId] = this.values;
          const row = db.sharedWidgets.get(widgetId);
          if (!row || row.status === "sync_pending") return null;
          row.status = status; row.updated_at = updatedAt;
          return { widget_id: widgetId };
        }
        if (sql.includes("INSERT INTO native_widget_viewer_state")) {
          const [targetKey, widgetId, viewerScope, revision, chatData, updatedAt] = this.values;
          const current = db.viewerStates.get(targetKey);
          if (current && current.viewer_scope !== viewerScope) return null;
          db.viewerStates.set(targetKey, {
            target_key: targetKey, widget_id: widgetId, viewer_scope: viewerScope,
            schema_version: 1, revision, chat_data: chatData,
            sync_status: "pending", updated_at: updatedAt,
          });
          return { target_key: targetKey };
        }
        if (sql.includes("SELECT widget_id, revision, chat_data, sync_status FROM native_widget_viewer_state")) {
          const [targetKey, viewerScope] = this.values;
          const row = db.viewerStates.get(targetKey);
          return row && row.viewer_scope === viewerScope ? row : null;
        }
        if (sql.includes("SELECT state FROM native_generation_controls")) {
          const [scope, chatId, threadId, draftId, expiresAfter] = this.values;
          const row = db.generations.get(scope + ":" + chatId + ":" + threadId + ":" + draftId);
          return row && row.expires_at > expiresAfter ? { state: row.state } : null;
        }
        if (sql.includes("SELECT enabled FROM native_public_history_preferences")) {
          const [scope] = this.values;
          return db.historyPrefs.has(scope) ? { enabled: db.historyPrefs.get(scope).enabled } : null;
        }
        if (sql.includes("COUNT(*) AS total_messages") && sql.includes("native_public_conversation_messages")) {
          const [scope, topicId = 0] = this.values;
          const rows = db.publicMessages.filter((item) => item.user_scope === scope && (item.message_thread_id ?? 0) === topicId);
          return {
            total_messages: rows.length,
            user_messages: rows.filter((item) => item.role === "user").length,
            assistant_messages: rows.filter((item) => item.role === "assistant").length,
            first_message_at: rows.length ? Math.min(...rows.map((item) => item.created_at)) : null,
            last_message_at: rows.length ? Math.max(...rows.map((item) => item.created_at)) : null,
          };
        }
        if (sql.includes("COUNT(*) AS total_messages")) {
          const [scope, topicId = 0] = this.values;
          const rows = db.messages.filter((item) => item.owner_scope === scope && (item.message_thread_id ?? 0) === topicId);
          return {
            total_messages: rows.length,
            user_messages: rows.filter((item) => item.role === "user").length,
            assistant_messages: rows.filter((item) => item.role === "assistant").length,
            first_message_at: rows.length ? Math.min(...rows.map((item) => item.created_at)) : null,
            last_message_at: rows.length ? Math.max(...rows.map((item) => item.created_at)) : null,
          };
        }
        if (sql.includes("SELECT payload_ciphertext FROM native_conversation_messages")) {
          const [scope] = this.values;
          const topicId = this.values.length === 3 ? this.values[1] : 0;
          const updateId = this.values.at(-1);
          const row = db.messages.find((item) =>
            item.owner_scope === scope && (item.message_thread_id ?? 0) === topicId &&
            item.update_id === updateId && item.role === "assistant"
          );
          return row ? { payload_ciphertext: row.payload_ciphertext } : null;
        }
        if (sql.includes("native_rate_limits")) {
          const [scope, windowStart] = this.values;
          let rate = db.rates.get(scope);
          if (!rate || rate.window_start !== windowStart) {
            rate = { owner_scope: scope, window_start: windowStart, request_count: 1 };
          } else {
            rate.request_count += 1;
          }
          db.rates.set(scope, rate);
          return { request_count: rate.request_count };
        }
        throw new Error("unexpected query");
      },
      async run() {
        if (sql.includes("INSERT INTO native_shared_widgets")) {
          const [widgetId, publicData, createdAt, updatedAt] = this.values;
          db.sharedWidgets.set(widgetId, {
            widget_id: widgetId, owner_scope: "owner", schema_version: 1, revision: 1,
            public_data: publicData, cache_time: 30, status: "active",
            lease_token: null, lease_until: 0, pending_revision: null,
            pending_public_data: null, last_error: null, last_edit_at: 0,
            created_at: createdAt, updated_at: updatedAt,
          });
          return { meta: { changes: 1 } };
        }
        if (sql.includes("UPDATE native_shared_widgets SET lease_token = NULL, lease_until = 0")) {
          const [lastError, widgetId, leaseToken] = this.values;
          const row = db.sharedWidgets.get(widgetId);
          if (row && row.lease_token === leaseToken) {
            row.lease_token = null; row.lease_until = 0;
            row.status = "sync_pending"; row.last_error = lastError;
          }
          return { meta: { changes: row ? 1 : 0 } };
        }
        if (sql.includes("UPDATE native_widget_viewer_state SET sync_status = 'synced'")) {
          const [targetKey, viewerScope, revision] = this.values;
          const row = db.viewerStates.get(targetKey);
          if (row && row.viewer_scope === viewerScope && (revision === undefined || row.revision === revision)) {
            row.sync_status = "synced";
          }
          return { meta: { changes: row ? 1 : 0 } };
        }
        if (sql.includes("INSERT INTO native_generation_controls")) {
          const [scope, chatId, threadId, draftId, expiresAt, createdAt, updatedAt] = this.values;
          const key = scope + ":" + chatId + ":" + threadId + ":" + draftId;
          db.generations.set(key, { owner_scope: scope, chat_id: chatId, message_thread_id: threadId, draft_id: draftId, state: "running", expires_at: expiresAt, created_at: createdAt, updated_at: updatedAt });
          return { meta: { changes: 1 } };
        }
        if (sql.includes("UPDATE native_generation_controls SET state = 'stopped'")) {
          const [updatedAt, scope, chatId, threadId, draftId, expiresAfter] = this.values;
          const key = scope + ":" + chatId + ":" + threadId + ":" + draftId;
          const row = db.generations.get(key);
          if (!row || row.state !== "running" || row.expires_at <= expiresAfter) return { meta: { changes: 0 } };
          row.state = "stopped";
          row.updated_at = updatedAt;
          return { meta: { changes: 1 } };
        }
        if (sql.includes("DELETE FROM native_generation_controls WHERE expires_at <=")) {
          const [nowSeconds] = this.values;
          let changes = 0;
          for (const [key, row] of db.generations) {
            if (row.expires_at <= nowSeconds) {
              db.generations.delete(key);
              changes += 1;
            }
          }
          return { meta: { changes } };
        }
        if (sql.includes("DELETE FROM native_generation_controls WHERE owner_scope = ?")) {
          const [scope, chatId, threadId, draftId] = this.values;
          const key = scope + ":" + chatId + ":" + threadId + ":" + draftId;
          const removed = db.generations.delete(key);
          return { meta: { changes: removed ? 1 : 0 } };
        }
        if (sql.includes("INSERT INTO native_public_history_preferences")) {
          const [scope, updatedAt] = this.values;
          db.historyPrefs.set(scope, { enabled: 1, updated_at: updatedAt });
          return { meta: { changes: 1 } };
        }
        if (sql.includes("DELETE FROM native_public_history_preferences")) {
          const [scope] = this.values;
          const removed = db.historyPrefs.delete(scope);
          return { meta: { changes: removed ? 1 : 0 } };
        }
        if (sql.includes("INSERT INTO native_public_conversation_messages")) {
          const [message_id, user_scope, update_id, payload_ciphertext, created_at] = this.values;
          const topicId = this.values.length === 6 ? this.values[5] : 0;
          const role = sql.includes("'user'") ? "user" : "assistant";
          if (!db.publicMessages.some((item) => item.user_scope === user_scope && item.update_id === update_id && item.role === role)) {
            db.publicMessages.push({ message_id, user_scope, update_id, role, payload_ciphertext, created_at, message_thread_id: topicId });
          }
          return { meta: { changes: 1 } };
        }
        if (sql.includes("DELETE FROM native_public_conversation_messages")) {
          const [scope] = this.values;
          const topicId = this.values.length === 2 ? this.values[1] : null;
          const before = db.publicMessages.length;
          db.publicMessages = db.publicMessages.filter((item) =>
            item.user_scope !== scope || (topicId !== null && (item.message_thread_id ?? 0) !== topicId)
          );
          return { meta: { changes: before - db.publicMessages.length } };
        }
        if (sql.includes("INSERT INTO native_conversation_messages")) {
          const [message_id, owner_scope, update_id, payload_ciphertext, created_at] = this.values;
          const topicId = this.values.length === 6 ? this.values[5] : 0;
          const role = sql.includes("'user'") ? "user" : "assistant";
          if (!db.messages.some((item) => item.update_id === update_id && item.role === role)) {
            db.messages.push({ message_id, owner_scope, update_id, role, payload_ciphertext, created_at, message_thread_id: topicId });
          }
          return { meta: { changes: 1 } };
        }
        if (sql.includes("DELETE FROM native_conversation_messages")) {
          const [scope] = this.values;
          const topicId = this.values.length === 2 ? this.values[1] : null;
          const before = db.messages.length;
          db.messages = db.messages.filter((item) =>
            item.owner_scope !== scope || (topicId !== null && (item.message_thread_id ?? 0) !== topicId)
          );
          return { meta: { changes: before - db.messages.length } };
        }
        throw new Error("unexpected query");
      },
    };
  }
}

function environment(db = new MemoryD1()) {
  return {
    ALLOWED_TELEGRAM_USER_ID: String(OWNER_ID),
    QUEUE_ENCRYPTION_KEY: KEY,
    AI_MODEL: "@cf/meta/llama-3.1-8b-instruct",
    NATIVE_DB: db,
  };
}






test("owner /giftinfo reads bounded unique-gift metadata without transaction methods", async () => {
  const calls = [];
  const sent = [];
  const result = await handleNativeTelegramUpdate(environment(), update("/giftinfo sample_gift_42"), {
    telegramMethod: async (_env, method, params) => {
      calls.push({ method, params });
      return {
        name: "sample_gift_42",
        number: 42,
        base_name: "Sample Gift",
        model: { name: "Aurora", rarity: "rare", rarity_per_mille: 120 },
        symbol: { name: "Star", rarity_per_mille: 80 },
        backdrop: { name: "Midnight", rarity_per_mille: 50 },
        is_premium: true,
        is_burned: false,
        is_from_blockchain: false,
        publisher_chat: { title: "Telegram" },
      };
    },
    sendMessage: async (_env, _chatId, text) => sent.push(text),
  });
  assert.equal(result.status, "gift_info_shown");
  assert.equal(calls.length, 1);
  assert.equal(calls[0].method, "getUniqueGift");
  assert.deepEqual(calls[0].params, { name: "sample_gift_42" });
  assert.match(sent[0], /Aurora/);
  assert.match(sent[0], /شماره یکتا: 42/);
  assert.match(sent[0], /کمیابی نماد: 80 از ۱۰۰۰/);
  assert.doesNotMatch(sent[0], /last_resale_amount|transfer|buy|sell/i);
});

test("owner /botsettings reports BotFullInfo without changing bot permissions", async () => {
  const calls = [];
  const sent = [];
  const result = await handleNativeTelegramUpdate(environment(), update("/botsettings"), {
    telegramMethod: async (_env, method, params) => {
      calls.push({ method, params });
      assert.equal(method, "getMe");
      return {
        id: 123456789,
        first_name: "EL_AI",
        active_usernames: ["MR_SIAVASH_EL_AI"],
        supports_inline_queries: true,
        inline_query_placeholder: "جست‌وجو در ابزارها",
        needs_inline_query_location: false,
        supports_guest_queries: true,
        supports_join_request_queries: true,
        can_communicate_with_bots: false,
        inline_feedback_share_denominator: 10,
        can_join_groups: false,
        can_read_all_group_messages: false,
        can_connect_to_business: false,
        can_manage_bots: false,
        has_topics_enabled: false,
        allows_users_to_create_topics: false,
        has_topic_sidebar: false,
        callback_query_mode: "default",
      };
    },
    sendMessage: async (_env, _chatId, text) => sent.push(text),
  });
  assert.equal(result.status, "bot_settings_reported");
  assert.equal(calls.length, 1);
  assert.match(sent[0], /BotFullInfo/);
  assert.match(sent[0], /Guest Mode: فعال/);
  assert.match(sent[0], /پردازش درخواست عضویت گروه: فعال/);
  assert.match(sent[0], /ارتباط ربات با ربات‌های دیگر: غیرفعال/);
  assert.match(sent[0], /۱ از 10/);
  assert.match(sent[0], /Topic Sidebar: غیرفعال/);
  assert.match(sent[0], /Inline placeholder: جست‌وجو در ابزارها/);
  assert.doesNotMatch(sent[0], /token|secret/i);
});

test("non-owner cannot read BotFullInfo settings report", async () => {
  const sent = [];
  const result = await handleNativeTelegramUpdate(environment(), {
    update_id: 8892,
    message: { text: "/botsettings", from: { id: 987654321 }, chat: { id: 987654321, type: "private" } },
  }, {
    telegramMethod: async () => { throw new Error("BotFullInfo must remain owner-only"); },
    sendMessage: async (_env, _chatId, text) => sent.push(text),
  });
  assert.equal(result.status, "owner_only");
  assert.equal(sent.length, 1);
});

test("guest message authorization validates query id, user and bounded text", () => {
  const guest = {
    guest_query_id: "guest-query-1",
    from: { id: 987654321, is_bot: false },
    chat: { id: -10012345, type: "supergroup" },
    text: "سلام، درباره پایتون توضیح بده",
  };
  const authorized = authorizeNativeGuestMessage({ guest_message: guest });
  assert.equal(authorized.queryId, "guest-query-1");
  assert.equal(authorized.userId, 987654321);
  assert.equal(authorized.text, guest.text);
  assert.equal(authorizeNativeGuestMessage({ guest_message: { ...guest, from: { id: 0 } } }), null);
  assert.equal(authorizeNativeGuestMessage({ guest_message: { ...guest, guest_query_id: "bad id" } }), null);
  assert.equal(authorizeNativeGuestMessage({ guest_message: { ...guest, text: "x".repeat(2001) } }), null);
  assert.equal(authorizeNativeGuestMessage({ guest_message: { ...guest, from: { id: 987654321, is_bot: true } } }), null);
});

test("Guest Mode is stateless and answers only through answerGuestQuery", async () => {
  const db = new MemoryD1();
  db.messages.push({
    owner_scope: "owner", update_id: 501, role: "user",
    payload_ciphertext: "owner-private-ciphertext", created_at: 1800000000,
  });
  const calls = [];
  const result = await handleNativeTelegramUpdate(environment(db), {
    update_id: 777001,
    guest_message: {
      guest_query_id: "guest-query-2",
      from: { id: 987654321, is_bot: false },
      chat: { id: -10012345, type: "supergroup" },
      text: "تفاوت تابع و کلاس چیست؟",
    },
  }, {
    now: () => 1800000000000,
    runAI: async (_env, _model, input) => {
      assert.equal(input.messages.filter(item => item.role === "user").at(-1).content, "تفاوت تابع و کلاس چیست؟");
      assert.equal(input.messages.some(item => item.content.includes("owner-private-ciphertext")), false);
      return { response: "تابع یک کار مشخص را انجام می‌دهد؛ کلاس قالب ساخت شیء است." };
    },
    telegramMethod: async (_env, method, params) => { calls.push({ method, params }); return true; },
  });
  assert.equal(result.status, "guest_answered");
  assert.equal(result.stored, false);
  assert.equal(result.private_context_used, false);
  assert.equal(db.conversationReads, 0);
  assert.equal(db.messages.length, 1);
  const answer = calls.find(call => call.method === "answerGuestQuery");
  assert.ok(answer);
  assert.equal(answer.params.guest_query_id, "guest-query-2");
  assert.equal(answer.params.result.type, "article");
  assert.match(answer.params.result.input_message_content.message_text, /تابع یک کار مشخص/);
});

test("owner can enable Guest Mode after webhook read-back without changing group or privacy settings", async () => {
  const calls = [];
  const sent = [];
  const env = {
    ...environment(),
    TELEGRAM_BOT_TOKEN: "test-token",
    TELEGRAM_WEBHOOK_SECRET: "x".repeat(32),
    TELEGRAM_WEBHOOK_URL: "https://example.workers.dev/telegram/webhook",
  };
  let reads = 0;
  const result = await handleNativeTelegramUpdate(env, update("/guest on"), {
    telegramMethod: async (_env, method, params) => {
      calls.push({ method, params });
      if (method === "getWebhookInfo") {
        reads += 1;
        return {
          url: env.TELEGRAM_WEBHOOK_URL,
          allowed_updates: reads === 1
            ? ["message", "inline_query", "callback_query", "widget_query", "shared_widget_query", "stopped_message_generation"]
            : ["message", "inline_query", "callback_query", "widget_query", "shared_widget_query", "guest_message", "stopped_message_generation"],
        };
      }
      if (method === "setWebhook") return true;
      if (method === "setMySettings") return true;
      if (method === "getMe") return { supports_guest_queries: true };
      throw new Error("unexpected method " + method);
    },
    sendMessage: async (_env, _chatId, text) => sent.push(text),
  });
  assert.equal(result.status, "guest_setting_updated");
  assert.equal(result.enabled, true);
  assert.deepEqual(calls.find(call => call.method === "setMySettings").params, { supports_guest_queries: true });
  const webhook = calls.find(call => call.method === "setWebhook");
  assert.ok(webhook.params.allowed_updates.includes("guest_message"));
  assert.equal(webhook.params.drop_pending_updates, false);
  assert.match(sent[0], /stateless/);
});

test("non-owner cannot change Guest Mode", async () => {
  const sent = [];
  const result = await handleNativeTelegramUpdate(environment(), {
    update_id: 8891,
    message: { text: "/guest on", from: { id: 987654321 }, chat: { id: 987654321, type: "private" } },
  }, { sendMessage: async (_env, _chatId, text) => sent.push(text) });
  assert.equal(result.status, "owner_only");
  assert.equal(sent.length, 1);
});

test("widget query authorization is limited to the invoking user's own private chat and known actions", () => {
  const base = {
    id: "widget-query-1",
    from: { id: 987654321, first_name: "Guest", username: "guest_user", language_code: "fa" },
    chat: { id: 987654321, type: "private" },
    message_id: 44,
    data: "profile",
  };
  const accepted = authorizeNativeWidgetQuery({ widget_query: base });
  assert.equal(accepted.userId, 987654321);
  assert.equal(accepted.chatId, 987654321);
  assert.equal(accepted.action, "profile");
  assert.equal(authorizeNativeWidgetQuery({ widget_query: { ...base, chat: { id: -1001, type: "supergroup" } } }), null);
  assert.equal(authorizeNativeWidgetQuery({ widget_query: { ...base, chat: { id: 987654322, type: "private" } } }), null);
  assert.equal(authorizeNativeWidgetQuery({ widget_query: { ...base, data: "/clear" } }), null);
  assert.equal(authorizeNativeWidgetQuery({ widget_query: { ...base, data: "" } }), null);
  assert.equal(authorizeNativeWidgetQuery({ widget_query: { ...base, data: "x".repeat(65) } }), null);
  assert.equal(authorizeNativeWidgetQuery({ widget_query: { ...base, data: "é".repeat(33) } }), null);
  const { data: _data, ...withoutData } = base;
  assert.equal(authorizeNativeWidgetQuery({ widget_query: withoutData }), null);
  assert.equal(authorizeNativeWidgetQuery({ widget_query: { ...base, message_id: 0 } }), null);
});

test("widget query answers profile data only for its authenticated viewer", async () => {
  const replies = [];
  const update = {
    update_id: 880,
    widget_query: {
      id: "widget-query-2",
      from: { id: 987654321, first_name: "Guest", username: "guest_user" },
      chat: { id: 987654321, type: "private" },
      message_id: 45,
      data: "profile",
    },
  };
  const result = await handleNativeTelegramUpdate(environment(), update, {
    telegramMethod: async (_env, method, params) => {
      replies.push({ method, params });
      return true;
    },
  });
  assert.equal(result.status, "widget_answered");
  assert.equal(result.action, "profile");
  assert.equal(replies.length, 1);
  assert.equal(replies[0].method, "answerWidgetQuery");
  const payload = JSON.parse(replies[0].params.data);
  assert.equal(payload.title, "👤 پروفایل کاربری");
  assert.ok(payload.lines.some(line => line.includes("Guest")));
  assert.ok(payload.lines.some(line => line.includes("987654321")));
  assert.ok(!payload.lines.some(line => line.includes(String(OWNER_ID))));
  assert.ok(Buffer.byteLength(replies[0].params.data, "utf8") <= 1024);
});

test("widget stats never read owner archive for public user with history disabled", async () => {
  const db = new MemoryD1();
  const replies = [];
  const result = await handleNativeTelegramUpdate(environment(db), {
    update_id: 881,
    widget_query: {
      id: "widget-query-3",
      from: { id: 987654321 },
      chat: { id: 987654321, type: "private" },
      message_id: 46,
      data: "stats",
    },
  }, {
    telegramMethod: async (_env, method, params) => {
      replies.push({ method, params });
      return true;
    },
  });
  assert.equal(result.status, "widget_answered");
  assert.equal(result.action, "stats");
  assert.equal(db.conversationReads, 0);
  const answer = JSON.parse(replies[0].params.data);
  assert.ok(answer.lines.some(line => line.includes("/history on")));
});

test("dashboard widget HTML fits Telegram's source and compressed size limits", async () => {
  const html = buildDashboardWidgetHtml();
  const rawBytes = Buffer.byteLength(html, "utf8");
  const stream = new Blob([html]).stream().pipeThrough(new CompressionStream("deflate"));
  const compressedBytes = Buffer.byteLength(await new Response(stream).arrayBuffer());
  assert.ok(rawBytes > 0 && rawBytes <= 32768, "Widget HTML must be at most 32 KB");
  assert.ok(compressedBytes <= 4096, "Widget HTML must be at most 4 KB after zlib compression");
  assert.doesNotMatch(html, /<script[^>]+src=/i);
  assert.doesNotMatch(html, /fetch\s*\(|XMLHttpRequest|WebSocket/i);
  assert.match(html, /TelegramWidget\.request/);
  assert.match(html, /typeof TelegramWidget/);
  assert.match(html, /MR_SIAVASH_EL_AI/);
});

test("Rich profile and stats renderers use native tables and expandable details", () => {
  const profile = buildProfileRichHtml(
    { id: 987654321, firstName: "Guest", username: "guest_user", languageCode: "fa" },
    { total_messages: 12, user_messages: 6, assistant_messages: 6, first_message_at: 1800000000, last_message_at: 1800000100 },
    true,
  );
  const stats = buildStatsRichHtml(
    { total_messages: 12, user_messages: 6, assistant_messages: 6, first_message_at: 1800000000, last_message_at: 1800000100 },
    true,
  );
  assert.match(profile, /<table bordered striped>/);
  assert.match(profile, /<details>/);
  assert.match(profile, /<tg-button-row/);
  assert.match(profile, /type="callback_data"/);
  assert.match(profile, /data="elai:menu"/);
  assert.match(profile, /Guest/);
  assert.match(stats, /<table bordered striped>/);
  assert.match(stats, /<details>/);
  assert.match(stats, /<tg-button-row/);
  assert.match(stats, /12/);
});

test("/start sends a private interactive widget and preserves existing webhook settings", async () => {
  const calls = [];
  const env = {
    ...environment(),
    TELEGRAM_BOT_TOKEN: "test-token",
    TELEGRAM_WEBHOOK_SECRET: "x".repeat(32),
    TELEGRAM_WEBHOOK_URL: "https://example.workers.dev/telegram/webhook",
  };
  const result = await handleNativeTelegramUpdate(env, update("/start"), {
    telegramMethod: async (_env, method, params) => {
      calls.push({ method, params });
      if (method === "getWebhookInfo") {
        return { url: env.TELEGRAM_WEBHOOK_URL, allowed_updates: ["message", "inline_query", "callback_query", "widget_query", "shared_widget_query", "stopped_message_generation"] };
      }
      if (method === "sendWidget") return { message_id: 100 };
      throw new Error("unexpected method " + method);
    },
  });
  assert.equal(result.status, "menu_shown");
  assert.equal(result.presentation, "widget");
  assert.ok(calls.some(call => call.method === "sendWidget"));
  const send = calls.find(call => call.method === "sendWidget");
  assert.equal(send.params.chat_id, CHAT_ID);
  assert.equal(send.params.allow_queries, true);
  assert.equal(send.params.height, 600);
  assert.equal(typeof send.params.html, "string");
  assert.equal(calls.some(call => call.method === "setWebhook"), false);
});

test("dashboard widget adds widget_query without dropping pending webhook updates", async () => {
  const calls = [];
  let webhookReads = 0;
  const env = {
    ...environment(),
    TELEGRAM_BOT_TOKEN: "test-token",
    TELEGRAM_WEBHOOK_SECRET: "x".repeat(32),
    TELEGRAM_WEBHOOK_URL: "https://example.workers.dev/telegram/webhook",
  };
  const result = await handleNativeTelegramUpdate(env, update("/menu"), {
    telegramMethod: async (_env, method, params) => {
      calls.push({ method, params });
      if (method === "getWebhookInfo") {
        webhookReads += 1;
        return {
          url: env.TELEGRAM_WEBHOOK_URL,
          allowed_updates: webhookReads === 1 ? ["message", "callback_query"] : ["message", "callback_query", "widget_query", "shared_widget_query", "stopped_message_generation"],
        };
      }
      if (method === "setWebhook") return true;
      if (method === "setMySettings") return true;
      if (method === "sendWidget") return { message_id: 101 };
      throw new Error("unexpected method " + method);
    },
  });
  assert.equal(result.presentation, "widget");
  const setWebhook = calls.find(call => call.method === "setWebhook");
  assert.ok(setWebhook.params.allowed_updates.includes("widget_query"));
  assert.ok(setWebhook.params.allowed_updates.includes("message"));
  assert.equal(setWebhook.params.drop_pending_updates, false);
});


test("Telegram stopped_message_generation cancels only the matching topic draft and preserves partial output", async () => {
  const db = new MemoryD1();
  const env = environment(db);
  let streamController;
  let draftResolve;
  const draftSeen = new Promise(resolve => { draftResolve = resolve; });
  const calls = [];
  const stream = new ReadableStream({
    start(controller) {
      streamController = controller;
      controller.enqueue(new TextEncoder().encode('data: {"response":"پاسخ نیمه‌کاره"}\n\n'));
    },
  });
  const deps = {
    now: () => 1800000000000,
    runAIStream: async () => stream,
    telegramMethod: async (_env, method, params) => {
      calls.push({ method, params });
      if (method === "sendRichMessageDraft") draftResolve(params);
      return true;
    },
  };
  const makeMessage = (id, text) => ({
    update_id: id,
    message: {
      text,
      from: { id: OWNER_ID },
      chat: { id: CHAT_ID, type: "private" },
      message_thread_id: 101,
    },
  });

  const generationPromise = handleNativeTelegramUpdate(
    env,
    makeMessage(99101, "لطفاً یک پاسخ طولانی تولید کن"),
    deps,
  );
  const draft = await draftSeen;
  assert.equal(draft.message_thread_id, 101);
  assert.equal(draft.can_stop, true);
  assert.equal(draft.keep_on_stop, true);
  assert.ok(Number.isInteger(draft.draft_id) && draft.draft_id > 0);

  const otherTopicStop = await handleNativeTelegramUpdate(env, {
    update_id: 99102,
    stopped_message_generation: {
      chat: { id: CHAT_ID, type: "private" },
      message_thread_id: 202,
      draft_id: draft.draft_id,
    },
  }, deps);
  assert.equal(otherTopicStop.status, "generation_stop_ignored");

  const stopped = await handleNativeTelegramUpdate(env, {
    update_id: 99103,
    stopped_message_generation: {
      chat: { id: CHAT_ID, type: "private" },
      message_thread_id: 101,
      draft_id: draft.draft_id,
    },
  }, deps);
  assert.equal(stopped.status, "generation_stop_applied");

  const result = await generationPromise;
  assert.equal(result.status, "generation_stopped");
  assert.equal(db.messages.length, 0, "a partial answer must not enter conversation history");
  assert.equal(db.generations.size, 0, "the control row must be removed after completion");
  const finalMessage = calls.find(item => item.method === "sendRichMessage");
  assert.ok(finalMessage);
  assert.equal(finalMessage.params.message_thread_id, 101);
  assert.match(finalMessage.params.rich_message.html, /تولید پاسخ متوقف شد/);
  assert.match(finalMessage.params.rich_message.html, /پاسخ نیمه‌کاره/);
  try { streamController.close(); } catch { /* the reader may already have cancelled it */ }
});

test("stopped generation events with malformed or non-private chat data are rejected", async () => {
  const db = new MemoryD1();
  const env = environment(db);
  const valid = {
    stopped_message_generation: {
      chat: { id: CHAT_ID, type: "private" },
      draft_id: 55,
    },
  };
  const invalidChat = await handleNativeTelegramUpdate(env, {
    ...valid,
    stopped_message_generation: { ...valid.stopped_message_generation, chat: { id: -1001, type: "supergroup" } },
  });
  assert.equal(invalidChat.status, "generation_stop_rejected");
  const invalidDraft = await handleNativeTelegramUpdate(env, {
    ...valid,
    stopped_message_generation: { ...valid.stopped_message_generation, draft_id: 0 },
  });
  assert.equal(invalidDraft.status, "generation_stop_rejected");
});

test("AI streaming sends short-lived rich drafts and persists a final rich message", async () => {
  const calls = [];
  const db = new MemoryD1();
  const stream = new ReadableStream({
    start(controller) {
      controller.enqueue(new TextEncoder().encode('data: {"response":"سلام "}\n\n'));
      controller.enqueue(new TextEncoder().encode('data: {"response":"جهان"}\n\n'));
      controller.enqueue(new TextEncoder().encode("data: [DONE]\n\n"));
      controller.close();
    },
  });
  const result = await handleNativeTelegramUpdate(environment(db), update("سلام"), {
    runAIStream: async () => stream,
    telegramMethod: async (_env, method, params) => {
      calls.push({ method, params });
      return true;
    },
  });
  assert.equal(result.status, "replied");
  assert.equal(result.presentation, "rich_message");
  const draft = calls.find(call => call.method === "sendRichMessageDraft");
  const finalMessage = calls.find(call => call.method === "sendRichMessage");
  assert.ok(draft);
  assert.ok(finalMessage);
  assert.match(finalMessage.params.rich_message.html, /سلام جهان/);
  assert.ok(Number.isInteger(draft.params.draft_id) && draft.params.draft_id > 0);
});


test("Rich Message navigation callback is authenticated and routes to the requested private command", async () => {
  const calls = [];
  const result = await handleNativeTelegramCallback(environment(), {
    update_id: 890,
    callback_query: {
      id: "callback-1",
      chat_instance: "test-chat-instance",
      data: "elai:profile",
      from: { id: 987654321, first_name: "Guest", username: "guest_user" },
      message: { message_id: 88, chat: { id: 987654321, type: "private" } },
    },
  }, {
    telegramMethod: async (_env, method, params) => {
      calls.push({ method, params });
      return true;
    },
  });
  assert.equal(result.status, "profile_shown");
  assert.ok(calls.some(call => call.method === "answerCallbackQuery"));
  assert.ok(calls.some(call => call.method === "sendRichMessage"));
  const rendered = calls.find(call => call.method === "sendRichMessage");
  assert.match(rendered.params.rich_message.html, /Guest/);
  assert.match(rendered.params.rich_message.html, /<tg-button-row/);
  assert.ok(rendered.params.reply_markup.inline_keyboard.flat().some(button => button.callback_data === "elai:menu"));
  assert.deepEqual(rendered.params.ephemeral_message_parameters, { callback_query_id: "callback-1" });
});

test("Rich Message navigation rejects callback queries outside the viewer's own private chat", async () => {
  const calls = [];
  const result = await handleNativeTelegramCallback(environment(), {
    update_id: 891,
    callback_query: {
      id: "callback-2",
      chat_instance: "test-chat-instance",
      data: "elai:profile",
      from: { id: 987654321 },
      message: { message_id: 89, chat: { id: -100123, type: "supergroup" } },
    },
  }, {
    telegramMethod: async (_env, method, params) => {
      calls.push({ method, params });
      return true;
    },
  });
  assert.equal(result.status, "callback_rejected");
  assert.equal(calls.length, 1);
  assert.equal(calls[0].method, "answerCallbackQuery");
});


test("rich callback responses use ephemeral sendMessage fallback when Rich Messages are unavailable", async () => {
  const calls = [];
  const result = await handleNativeTelegramCallback(environment(), {
    update_id: 892,
    callback_query: {
      id: "callback-ephemeral-fallback",
      chat_instance: "test-chat-instance",
      data: "elai:tools",
      from: { id: 987654321 },
      message: { message_id: 90, chat: { id: 987654321, type: "private" } },
    },
  }, {
    telegramMethod: async (_env, method, params) => {
      calls.push({ method, params });
      if (method === "sendRichMessage") throw new Error("rich_message_not_supported");
      return true;
    },
  });

  assert.equal(result.status, "replied");
  const fallback = calls.find(call => call.method === "sendMessage");
  assert.ok(fallback);
  assert.deepEqual(fallback.params.ephemeral_message_parameters, {
    callback_query_id: "callback-ephemeral-fallback",
  });
});


test("inline_message_id callbacks route to an ephemeral response without inventing a chat destination", async () => {
  const calls = [];
  const result = await handleNativeTelegramCallback(environment(), {
    update_id: 893,
    callback_query: {
      id: "inline-callback-1",
      chat_instance: "test-chat-instance",
      data: "elai:profile",
      from: { id: 987654321, first_name: "Inline Guest", username: "inline_guest" },
      inline_message_id: "AAEAAAGInlineMessageId",
    },
  }, {
    telegramMethod: async (_env, method, params) => {
      calls.push({ method, params });
      return true;
    },
  });

  assert.equal(result.status, "profile_shown");
  assert.ok(calls.some(call => call.method === "answerCallbackQuery"));
  const response = calls.find(call => call.method === "sendRichMessage");
  assert.ok(response);
  assert.equal(Object.hasOwn(response.params, "chat_id"), false);
  assert.deepEqual(response.params.ephemeral_message_parameters, {
    callback_query_id: "inline-callback-1",
  });
  assert.match(response.params.rich_message.html, /Inline Guest/);
});

test("inline menu callbacks use an ephemeral Rich Message and never create a persistent Widget", async () => {
  const calls = [];
  const result = await handleNativeTelegramCallback(environment(), {
    update_id: 894,
    callback_query: {
      id: "inline-menu-callback",
      chat_instance: "test-chat-instance",
      data: "elai:menu",
      from: { id: 987654321, first_name: "Guest" },
      inline_message_id: "AAEAAAGInlineDashboard",
    },
  }, {
    telegramMethod: async (_env, method, params) => {
      calls.push({ method, params });
      return true;
    },
  });

  assert.equal(result.presentation, "ephemeral_rich_message");
  assert.equal(calls.some(call => call.method === "sendWidget"), false);
  const response = calls.find(call => call.method === "sendRichMessage");
  assert.ok(response);
  assert.equal(Object.hasOwn(response.params, "chat_id"), false);
  assert.deepEqual(response.params.ephemeral_message_parameters, {
    callback_query_id: "inline-menu-callback",
  });
});

test("callback query validation rejects missing chat_instance, invalid update IDs, and conflicting origins", async () => {
  const validBase = {
    id: "callback-validation",
    chat_instance: "test-chat-instance",
    data: "elai:profile",
    from: { id: 987654321 },
    message: { message_id: 91, chat: { id: 987654321, type: "private" } },
  };
  const invalidUpdates = [
    {
      name: "missing chat_instance",
      update: { update_id: 895, callback_query: { ...validBase, chat_instance: undefined } },
    },
    {
      name: "invalid update_id",
      update: { update_id: "896", callback_query: validBase },
    },
    {
      name: "conflicting inline and chat message origins",
      update: {
        update_id: 897,
        callback_query: { ...validBase, inline_message_id: "AAEAAAGInlineMessageId" },
      },
    },
  ];

  for (const item of invalidUpdates) {
    const calls = [];
    const result = await handleNativeTelegramCallback(environment(), item.update, {
      telegramMethod: async (_env, method, params) => {
        calls.push({ method, params });
        return true;
      },
    });
    assert.equal(result.status, "callback_rejected", item.name);
    assert.deepEqual(calls.map(call => call.method), ["answerCallbackQuery"], item.name);
  }
});

test("owner /callbackmode changes only callback_query_mode and verifies Bot API readback", async () => {
  const calls = [];
  let mode = "default";
  const result = await handleNativeTelegramUpdate(environment(), update("/callbackmode inline"), {
    telegramMethod: async (_env, method, params) => {
      calls.push({ method, params });
      if (method === "getMe") return { callback_query_mode: mode };
      if (method === "setMySettings") {
        assert.deepEqual(params, { callback_query_mode: "inline" });
        mode = params.callback_query_mode;
        return true;
      }
      throw new Error("unexpected Telegram method " + method);
    },
    sendMessage: async () => true,
  });

  assert.equal(result.status, "callback_mode_updated");
  assert.equal(result.mode, "inline");
  assert.deepEqual(calls.map(call => call.method), ["getMe", "setMySettings", "getMe"]);
  assert.deepEqual(calls[1].params, { callback_query_mode: "inline" });
});

test("non-owner cannot change Callback Query Mode", async () => {
  const calls = [];
  const sent = [];
  const result = await handleNativeTelegramUpdate(environment(), {
    update_id: 895,
    message: {
      text: "/callbackmode auto",
      from: { id: 987654321 },
      chat: { id: 987654321, type: "private" },
    },
  }, {
    telegramMethod: async (_env, method, params) => { calls.push({ method, params }); return true; },
    sendMessage: async (_env, _chatId, text) => sent.push(text),
  });

  assert.equal(result.status, "owner_only");
  assert.equal(calls.length, 0);
  assert.match(sent[0], /فقط در اختیار مالک/);
});

test("ephemeral media delivery supports callback replies and receiver-targeted messages", async () => {
  const calls = [];
  const telegramMethod = async (_env, method, params) => {
    calls.push({ method, params });
    return { message_id: 45 };
  };

  await sendNativeEphemeralMedia(environment(), { callbackQueryId: "media-callback-1" }, {
    type: "photo",
    fileId: "telegram-photo-file-id",
    caption: "نتیجه پردازش",
  }, { telegramMethod });

  await sendNativeEphemeralMedia(environment(), { chatId: -10012345, receiverUserId: 987654321 }, {
    type: "video",
    fileId: "telegram-video-file-id",
    caption: "پیش‌نمایش موقت",
    showCaptionAboveMedia: true,
  }, { telegramMethod });

  assert.deepEqual(calls.map(call => call.method), ["sendPhoto", "sendVideo"]);
  assert.equal(Object.hasOwn(calls[0].params, "chat_id"), false);
  assert.deepEqual(calls[0].params.ephemeral_message_parameters, {
    callback_query_id: "media-callback-1",
  });
  assert.equal(calls[0].params.photo, "telegram-photo-file-id");
  assert.equal(calls[1].params.chat_id, -10012345);
  assert.deepEqual(calls[1].params.ephemeral_message_parameters, {
    receiver_user_id: 987654321,
  });
  assert.equal(calls[1].params.video, "telegram-video-file-id");
  assert.equal(calls[1].params.show_caption_above_media, true);
});

test("ephemeral message edit and delete helpers use the official target tuple", async () => {
  const calls = [];
  const target = { chatId: -10012345, receiverUserId: 987654321, ephemeralMessageId: 88 };
  const telegramMethod = async (_env, method, params) => {
    calls.push({ method, params });
    return true;
  };

  await editNativeEphemeralMessageText(environment(), target, "متن جدید", {
    parseMode: "HTML",
    replyMarkup: { inline_keyboard: [[{ text: "بازگشت", callback_data: "elai:menu" }]] },
  }, { telegramMethod });
  await editNativeEphemeralMessageMedia(environment(), target, {
    type: "photo",
    media: "telegram-photo-file-id",
    caption: "کپشن جدید",
  }, {}, { telegramMethod });
  await editNativeEphemeralMessageCaption(environment(), target, "کپشن ویرایش‌شده", {}, { telegramMethod });
  await editNativeEphemeralMessageReplyMarkup(environment(), target, { inline_keyboard: [] }, { telegramMethod });
  await deleteNativeEphemeralMessage(environment(), target, { telegramMethod });
  await editNativeInlineMessageReplyMarkup(environment(), "AAEAAAGInlineMessageId", {
    inline_keyboard: [[{ text: "باز کردن", callback_data: "elai:menu" }]],
  }, { telegramMethod });

  assert.deepEqual(calls.map(call => call.method), [
    "editEphemeralMessageText",
    "editEphemeralMessageMedia",
    "editEphemeralMessageCaption",
    "editEphemeralMessageReplyMarkup",
    "deleteEphemeralMessage",
    "editMessageReplyMarkup",
  ]);
  for (const call of calls.slice(0, 5)) {
    assert.equal(call.params.chat_id, -10012345);
    assert.equal(call.params.receiver_user_id, 987654321);
    assert.equal(call.params.ephemeral_message_id, 88);
  }
  assert.equal(calls[0].params.parse_mode, "HTML");
  assert.equal(calls[1].params.media.media, "telegram-photo-file-id");
  assert.deepEqual(calls[4].params, {
    chat_id: -10012345,
    receiver_user_id: 987654321,
    ephemeral_message_id: 88,
  });
  assert.equal(calls[5].params.inline_message_id, "AAEAAAGInlineMessageId");
  assert.equal(Object.hasOwn(calls[5].params, "chat_id"), false);
});

test("ephemeral media helpers reject untrusted URLs and malformed edit targets", async () => {
  await assert.rejects(
    sendNativeEphemeralMedia(environment(), { callbackQueryId: "media-callback-2" }, {
      type: "photo",
      fileId: "https://example.invalid/photo.jpg",
    }, { telegramMethod: async () => true }),
    /ephemeral_media_file_id_invalid/,
  );
  await assert.rejects(
    editNativeEphemeralMessageText(environment(), {
      chatId: -10012345,
      receiverUserId: 0,
      ephemeralMessageId: 88,
    }, "متن", {}, { telegramMethod: async () => true }),
    /ephemeral_message_target_invalid/,
  );
});

test("owner /me shows only the current sender profile and this bot's stored conversation counts", async () => {
  const db = new MemoryD1();
  db.messages.push(
    { owner_scope: "owner", update_id: 1, role: "user", payload_ciphertext: await encryptConversationPayload("سلام", KEY), created_at: 1800000000 },
    { owner_scope: "owner", update_id: 1, role: "assistant", payload_ciphertext: await encryptConversationPayload("درود", KEY), created_at: 1800000001 },
    { owner_scope: "other", update_id: 2, role: "user", payload_ciphertext: "not-readable", created_at: 1700000000 },
  );
  const sent = [];
  const result = await handleNativeTelegramUpdate(environment(db), update("/me", {
    from: { id: OWNER_ID, first_name: "Siavash", last_name: "Bot", username: "MR_SIAVASH_IR_BOT", language_code: "fa" },
  }), { sendMessage: async (_env, _chatId, text) => sent.push(text) });
  assert.equal(result.status, "profile_shown");
  assert.match(sent[0], /Siavash Bot/);
  assert.match(sent[0], /@MR_SIAVASH_IR_BOT/);
  assert.match(sent[0], /شناسه عددی خودت/);
  assert.match(sent[0], /پیام‌های ثبت‌شده شما: 1/);
  assert.match(sent[0], /پاسخ‌های ثبت‌شده EL_AI: 1/);
  assert.match(sent[0], /فقط پیام‌های گفت‌وگوی همین حساب با EL_AI/);
  assert.doesNotMatch(sent[0], /not-readable/);
  assert.match(sent[0], /تاریخ ساخت حساب: از Bot API قابل دریافت نیست/);
});

test("owner /search searches only the encrypted private EL_AI archive and returns bounded excerpts", async () => {
  const db = new MemoryD1();
  db.messages.push(
    { owner_scope: "owner", update_id: 1, role: "user", payload_ciphertext: await encryptConversationPayload("یادگیری پایتون و طراحی پروژه", KEY), created_at: 1800000000 },
    { owner_scope: "owner", update_id: 2, role: "assistant", payload_ciphertext: await encryptConversationPayload("برای پایتون از تمرین شروع کن", KEY), created_at: 1800000100 },
    { owner_scope: "other", update_id: 3, role: "user", payload_ciphertext: await encryptConversationPayload("پایتون محرمانه", KEY), created_at: 1800000200 },
  );
  const sent = [];
  const result = await handleNativeTelegramUpdate(environment(db), update("/search پایتون"), {
    sendMessage: async (_env, _chatId, text) => sent.push(text),
  });
  assert.equal(result.status, "archive_search_completed");
  assert.equal(result.matches, 2);
  assert.match(sent[0], /یادگیری پایتون/);
  assert.match(sent[0], /برای پایتون/);
  assert.doesNotMatch(sent[0], /پایتون محرمانه/);
  assert.match(sent[0], /آرشیو خصوصی همین حساب/);
});


test("public users can view their own profile without seeing owner archive statistics", async () => {
  const db = new MemoryD1();
  db.messages.push({ owner_scope: "owner", update_id: 400, role: "user", payload_ciphertext: "owner-only-ciphertext", created_at: 10 });
  const sent = [];
  const publicUpdate = {
    update_id: 520,
    message: {
      text: "/me",
      from: { id: 987654321, first_name: "Public", last_name: "Member", username: "public_member", language_code: "fa" },
      chat: { id: 987654321, type: "private" },
    },
  };
  const result = await handleNativeTelegramUpdate(environment(db), publicUpdate, {
    sendMessage: async (_env, _chatId, text) => sent.push(text),
  });
  assert.equal(result.status, "profile_shown");
  assert.match(sent[0], /Public Member/);
  assert.match(sent[0], /@public_member/);
  assert.match(sent[0], /987654321/);
  assert.match(sent[0], /history on/);
  assert.doesNotMatch(sent[0], /owner-only-ciphertext|24/);
  assert.equal(db.conversationReads, 0);
});

test("public history is opt-in, encrypted, per-user, searchable and removable", async () => {
  const db = new MemoryD1();
  const sent = [];
  const publicUpdate = (id, text) => ({
    update_id: id,
    message: { text, from: { id: 987654321 }, chat: { id: 987654321, type: "private" } },
  });
  const deps = {
    now: () => 1800000000000,
    sendMessage: async (_env, _chatId, text) => sent.push(text),
    runAI: async () => ({ response: "پاسخ خصوصی پایتون" }),
  };

  const disabledSearch = await handleNativeTelegramUpdate(environment(db), publicUpdate(530, "/search پایتون"), deps);
  assert.equal(disabledSearch.status, "history_opt_in_required");
  assert.equal(db.publicMessages.length, 0);

  const enabled = await handleNativeTelegramUpdate(environment(db), publicUpdate(531, "/history on"), deps);
  assert.equal(enabled.status, "public_history_enabled");
  const conversation = await handleNativeTelegramUpdate(environment(db), publicUpdate(532, "درباره پایتون توضیح بده"), deps);
  assert.equal(conversation.status, "replied");
  assert.equal(db.publicMessages.length, 2);
  assert.ok(db.publicMessages.every(item => !item.payload_ciphertext.includes("پایتون")));

  const search = await handleNativeTelegramUpdate(environment(db), publicUpdate(533, "/search پایتون"), deps);
  assert.equal(search.status, "archive_search_completed");
  assert.equal(search.matches, 2);
  assert.ok(sent.at(-1).includes("پایتون"));

  const stranger = await handleNativeTelegramUpdate(environment(db), {
    update_id: 534,
    message: { text: "/search پایتون", from: { id: 987654322 }, chat: { id: 987654322, type: "private" } },
  }, deps);
  assert.equal(stranger.status, "history_opt_in_required");

  const disabled = await handleNativeTelegramUpdate(environment(db), publicUpdate(535, "/history off"), deps);
  assert.equal(disabled.status, "public_history_disabled");
  assert.equal(db.publicMessages.length, 0);
  assert.equal(db.historyPrefs.has("user:987654321"), false);
});

test("public menu and sticker tools are available to non-owner private-chat users", async () => {
  const sent = [];
  const publicMessage = {
    update_id: 540,
    message: { text: "/menu", from: { id: 987654321, first_name: "Guest" }, chat: { id: 987654321, type: "private" } },
  };
  const menu = await handleNativeTelegramUpdate(environment(), publicMessage, {
    sendMessage: async (_env, _chatId, text, markup, parseMode) => sent.push({ text, markup, parseMode }),
  });
  assert.equal(menu.status, "menu_shown");
  assert.equal(sent[0].parseMode, undefined);
  assert.equal(menu.presentation, "rich_message_fallback");
  assert.match(sent[0].text, /مرکز ابزارها/);
  assert.equal(sent[0].markup.keyboard.flat().some(button => button.text === "/namechk"), true);
  assert.equal(sent[0].markup.keyboard.flat().some(button => button.text === "/history"), true);

  const stickerSent = [];
  const sticker = await handleNativeTelegramUpdate(environment(), {
    update_id: 541,
    message: {
      sticker: { set_name: "PublicPack", emoji: "⭐", width: 512, height: 512 },
      from: { id: 987654321 },
      chat: { id: 987654321, type: "private" },
    },
  }, {
    sendMessage: async (_env, _chatId, text) => stickerSent.push(text),
    telegramMethod: async (_env, method) => {
      assert.equal(method, "getStickerSet");
      return { title: "Public Pack", stickers: [{}, {}] };
    },
  });
  assert.equal(sticker.status, "sticker_info_shown");
  assert.match(stickerSent[0], /Public Pack/);
});

test("public group stats require the requester and bot to be admins, not the bot owner", async () => {
  const sent = [];
  const calls = [];
  const requester = 987654321;
  const deps = {
    sendMessage: async (_env, _chatId, text) => sent.push(text),
    telegramMethod: async (_env, method, params) => {
      calls.push({ method, params });
      if (method === "getChat") return { id: -1001234567890, type: "supergroup", title: "Public Study", username: "public_study" };
      if (method === "getMe") return { id: 777 };
      if (method === "getChatMember") return { status: "administrator" };
      if (method === "getChatMemberCount") return 64;
      if (method === "getChatAdministrators") return [{ status: "creator" }, { status: "administrator" }];
      throw new Error("unexpected method");
    },
  };
  const update = {
    update_id: 550,
    message: { text: "/gpinfo @public_study", from: { id: requester }, chat: { id: requester, type: "private" } },
  };
  const result = await handleNativeTelegramUpdate(environment(), update, deps);
  assert.equal(result.status, "group_info_shown");
  assert.equal(result.member_count, 64);
  assert.ok(calls.some(call => call.method === "getChatMember" && call.params.user_id === requester));
  assert.ok(calls.some(call => call.method === "getChatMember" && call.params.user_id === 777));
  assert.match(sent[0], /تعداد اعضا: 64/);
});

test("public group stats do not return counts when the requester is not an administrator", async () => {
  const calls = [];
  const sent = [];
  const requester = 987654321;
  const result = await handleNativeTelegramUpdate(environment(), {
    update_id: 551,
    message: { text: "/gpinfo @public_study", from: { id: requester }, chat: { id: requester, type: "private" } },
  }, {
    sendMessage: async (_env, _chatId, text) => sent.push(text),
    telegramMethod: async (_env, method) => {
      calls.push(method);
      if (method === "getChat") return { id: -1001234567890, type: "supergroup", title: "Public Study" };
      if (method === "getMe") return { id: 777 };
      if (method === "getChatMember") return { status: "member" };
      throw new Error("aggregate access must be denied");
    },
  });
  assert.equal(result.status, "chat_admin_required");
  assert.ok(!calls.includes("getChatMemberCount"));
  assert.match(sent[0], /حساب شما باید/);
});

test("phone command validates E.164 structure without attempting identity lookup", async () => {
  const sent = [];
  let apiCalls = 0;
  const deps = {
    sendMessage: async (_env, _chatId, text) => sent.push(text),
    telegramMethod: async () => { apiCalls += 1; throw new Error("must not be called"); },
  };
  const valid = await handleNativeTelegramUpdate(environment(), update("/number +49 (151) 12345678"), deps);
  const invalid = await handleNativeTelegramUpdate(environment(), update("/number 004915112345678"), deps);
  assert.equal(valid.status, "phone_format_valid");
  assert.equal(invalid.status, "invalid_phone_format");
  assert.match(sent[0], /قالب بین‌المللی E\.164 سازگار است/);
  assert.match(sent[0], /مالکیت، هویت، موقعیت یا فعال‌بودن شماره بررسی نمی‌شود/);
  assert.equal(apiCalls, 0);
});

test("username check resolves public groups/channels only, not person accounts or username history", async () => {
  const sent = [];
  const deps = {
    sendMessage: async (_env, _chatId, text) => sent.push(text),
    telegramMethod: async (_env, method, params) => {
      assert.equal(method, "getChat");
      assert.equal(params.chat_id, "@public_room");
      return { id: -1001234567890, type: "channel", title: "Public Room", username: "public_room" };
    },
  };
  const result = await handleNativeTelegramUpdate(environment(), update("/uchk @public_room"), deps);
  assert.equal(result.status, "public_chat_resolved");
  assert.match(sent[0], /Public Room/);
  assert.match(sent[0], /@public_room/);
  assert.match(sent[0], /فقط اطلاعات عمومی فعلی/);
  assert.match(sent[0], /تاریخچه نام‌های قبلی افراد/);
});

test("/ginfo is a documented alias for current public group/channel information", async () => {
  const sent = [];
  let lookupCount = 0;
  const deps = {
    sendMessage: async (_env, _chatId, text) => sent.push(text),
    telegramMethod: async (_env, method, params) => {
      assert.equal(method, "getChat");
      assert.equal(params.chat_id, "@public_room");
      lookupCount += 1;
      return { id: -1001234567890, type: "supergroup", title: "Public Room", username: "public_room", description: "Public group description" };
    },
  };
  const result = await handleNativeTelegramUpdate(environment(), update("/ginfo @public_room"), deps);
  assert.equal(result.status, "public_chat_resolved");
  assert.equal(lookupCount, 1);
  assert.match(sent[0], /Public Room/);
  assert.match(sent[0], /اطلاعات عمومی فعلی/);
});

test("group stats require both the bot and owner to be administrators and expose counts only", async () => {
  const sent = [];
  const calls = [];
  const deps = {
    sendMessage: async (_env, _chatId, text) => sent.push(text),
    telegramMethod: async (_env, method, params) => {
      calls.push({ method, params });
      if (method === "getChat") return { id: -1001234567890, type: "supergroup", title: "Study Group", username: "study_group", description: "Public study room" };
      if (method === "getMe") return { id: 777 };
      if (method === "getChatMember") return { status: "administrator" };
      if (method === "getChatMemberCount") return 64;
      if (method === "getChatAdministrators") return [
        { status: "creator", user: { id: 1, username: "private_admin" } },
        { status: "administrator", user: { id: 2, username: "another_admin" } },
      ];
      throw new Error("unexpected method");
    },
  };
  const result = await handleNativeTelegramUpdate(environment(), update("/gpinfo @study_group"), deps);
  assert.equal(result.status, "group_info_shown");
  assert.equal(result.member_count, 64);
  assert.match(sent[0], /تعداد اعضا: 64/);
  assert.match(sent[0], /تعداد مدیران: 2/);
  assert.doesNotMatch(sent[0], /private_admin|another_admin/);
  assert.ok(calls.some((call) => call.method === "getChatMember" && call.params.user_id === OWNER_ID));
  assert.ok(calls.some((call) => call.method === "getChatMember" && call.params.user_id === 777));
});

test("group stats do not enumerate data unless both bot and owner admin checks pass", async () => {
  const sent = [];
  const calls = [];
  const deps = {
    sendMessage: async (_env, _chatId, text) => sent.push(text),
    telegramMethod: async (_env, method) => {
      calls.push(method);
      if (method === "getChat") return { id: -1001234567890, type: "supergroup", title: "Private Study" };
      if (method === "getMe") return { id: 777 };
      if (method === "getChatMember") return { status: "member" };
      throw new Error("member counts must not be queried");
    },
  };
  const result = await handleNativeTelegramUpdate(environment(), update("/gpinfo @study_group"), deps);
  assert.equal(result.status, "chat_admin_required");
  assert.ok(!calls.includes("getChatMemberCount"));
  assert.ok(!calls.includes("getChatAdministrators"));
  assert.match(sent[0], /هم خود ربات و هم حساب شما/);
});

test("sticker updates return pack metadata without file identifiers or creator identity", async () => {
  const sent = [];
  const calls = [];
  const result = await handleNativeTelegramUpdate(environment(), update(undefined, {
    sticker: {
      file_id: "secret-file-id", file_unique_id: "secret-unique-id", set_name: "CatsPack",
      emoji: "🐱", width: 512, height: 512, is_animated: true,
    },
  }), {
    sendMessage: async (_env, _chatId, text) => sent.push(text),
    telegramMethod: async (_env, method, params) => {
      calls.push({ method, params });
      if (method === "getStickerSet") return {
        title: "Cats Pack", name: "CatsPack",
        stickers: [{ file_id: "must-not-be-shown" }],
        creator: { username: "creator_private" },
      };
      throw new Error("unexpected method");
    },
  });
  assert.equal(result.status, "sticker_info_shown");
  assert.equal(calls[0].method, "getStickerSet");
  assert.equal(calls[0].params.name, "CatsPack");
  assert.match(sent[0], /Cats Pack/);
  assert.match(sent[0], /تعداد استیکرهای بسته: 1/);
  assert.match(sent[0], /شناسه فایل و اطلاعات سازنده نمایش داده نمی‌شود/);
  assert.doesNotMatch(sent[0], /secret-file-id|must-not-be-shown|creator_private/);
});


test("public users can trigger sticker inspection without exposing file identifiers", async () => {
  const sent = [];
  const result = await handleNativeTelegramUpdate(environment(), {
    update_id: 523,
    message: {
      sticker: { set_name: "PublicPack", emoji: "⭐", width: 512, height: 512 },
      from: { id: 987654321 },
      chat: { id: 987654321, type: "private" },
    },
  }, { sendMessage: async (_env, _chatId, text) => sent.push(text) });
  assert.equal(result.status, "sticker_info_shown");
  assert.equal(sent.length, 1);
});

test("owner and public users both receive the persistent dashboard keyboard", async () => {
  const ownerSent = [];
  const owner = await handleNativeTelegramUpdate(environment(), update("/menu"), {
    sendMessage: async (_env, _chatId, text, replyMarkup, parseMode) => ownerSent.push({ text, replyMarkup, parseMode }),
  });
  assert.equal(owner.status, "menu_shown");
  assert.equal(ownerSent[0].replyMarkup.resize_keyboard, true);
  assert.equal(ownerSent[0].replyMarkup.keyboard.flat().some((button) => button.text === "/me"), true);
  assert.equal(ownerSent[0].parseMode, undefined);

  const publicSent = [];
  const publicResult = await handleNativeTelegramUpdate(environment(), {
    update_id: 522, message: { text: "/menu", from: { id: 987654321 }, chat: { id: 987654321, type: "private" } },
  }, { sendMessage: async (_env, _chatId, text, replyMarkup) => publicSent.push({ text, replyMarkup }) });
  assert.equal(publicResult.status, "menu_shown");
  assert.equal(publicSent[0].replyMarkup.resize_keyboard, true);
});

test("parses Telegram commands with optional bot suffix", () => {
  assert.deepEqual(parseNativeCommand("/help@sample_bot now"), {
    command: "/help",
    args: ["now"],
  });
  assert.deepEqual(parseNativeCommand("سلام دنیا"), {
    command: "",
    args: [],
  });
});

test("authorizes any user in their own private chat and marks owner status", () => {
  const owner = authorizeNativeMessage(update("سلام"), String(OWNER_ID));
  assert.equal(owner.userId, OWNER_ID);
  assert.equal(owner.isOwner, true);
  const publicUser = authorizeNativeMessage(
    { update_id: 502, message: { text: "سلام", from: { id: 987654321 }, chat: { id: 987654321, type: "private" } } },
    String(OWNER_ID),
  );
  assert.equal(publicUser.userId, 987654321);
  assert.equal(publicUser.isOwner, false);
  assert.equal(
    authorizeNativeMessage({ update_id: 503, message: { text: "سلام", from: { id: 987654321 }, chat: { id: CHAT_ID, type: "private" } } }, String(OWNER_ID)),
    null,
  );
  assert.equal(
    authorizeNativeMessage(update("سلام", { chat: { id: CHAT_ID, type: "group" } }), String(OWNER_ID)),
    null,
  );
});


test("rejects empty and oversized owner messages", () => {
  assert.equal(authorizeNativeMessage(update("   "), String(OWNER_ID)), null);
  assert.equal(authorizeNativeMessage(update("x".repeat(3000)), String(OWNER_ID)), null);
});


test("private topic manager creates, renames, links and deletes only after explicit confirmation", async () => {
  const calls = [];
  const sent = [];
  const cleanup = [];
  const confirmations = new Map();
  const baseDb = new MemoryD1();
  const env = environment(baseDb);
  env.NATIVE_DB = {
    prepare(sql) {
      if (sql.startsWith("SELECT message_thread_id FROM native_") ||
          sql.startsWith("SELECT confirmation_id FROM native_topic_delete_confirmations") ||
          sql.startsWith("SELECT draft_id FROM native_generation_controls") ||
          sql.startsWith("SELECT update_id FROM native_bot_invite_audit") ||
          sql.startsWith("SELECT update_id, state, lease_until, processed_at FROM native_processed_updates")) {
        return { all: async () => ({ results: [] }) };
      }
      if (sql.startsWith("INSERT INTO native_topic_delete_confirmations")) {
        return {
          values: [],
          bind(...values) { this.values = values; return this; },
          async run() {
            const [confirmationId, scope, chatId, threadId, tokenHash, expiresAt] = this.values;
            confirmations.set(scope + ":" + chatId + ":" + threadId, {
              confirmationId, scope, chatId, threadId, tokenHash, expiresAt,
            });
            return { meta: { changes: 1 } };
          },
        };
      }
      if (sql.startsWith("DELETE FROM native_topic_delete_confirmations")) {
        return {
          values: [],
          bind(...values) { this.values = values; return this; },
          async first() {
            const [scope, chatId, threadId, tokenHash, nowSeconds] = this.values;
            const key = scope + ":" + chatId + ":" + threadId;
            const row = confirmations.get(key);
            if (!row || row.tokenHash !== tokenHash || row.expiresAt <= nowSeconds) return null;
            confirmations.delete(key);
            return { confirmation_id: row.confirmationId };
          },
        };
      }
      if (sql.startsWith("DELETE FROM native_")) {
        return {
          values: [],
          bind(...values) { this.values = values; return this; },
          async run() {
            cleanup.push({ sql, values: this.values });
            return { meta: { changes: 1 } };
          },
        };
      }
      return baseDb.prepare(sql);
    },
  };
  const deps = {
    telegramMethod: async (_env, method, params) => {
      calls.push({ method, params });
      if (method === "getMe") return { has_topics_enabled: true, username: "MR_SIAVASH_EL_AI" };
      if (method === "createForumTopic") return { message_thread_id: 501, name: params.name };
      if (method === "editForumTopic") return true;
      if (method === "deleteForumTopic") return true;
      throw new Error("unexpected Telegram method " + method);
    },
    sendMessage: async (_env, chatId, text, _markup, _parseMode, _ephemeral, threadId) => {
      sent.push({ chatId, text, threadId: threadId ?? 0 });
    },
  };

  const insideTopic = await handleNativeTelegramUpdate(
    env,
    update("/topic create نباید ساخته شود", { message_thread_id: 900 }),
    deps,
  );
  assert.equal(insideTopic.status, "topic_manager_requires_root_chat");
  assert.equal(calls.length, 0);

  const created = await handleNativeTelegramUpdate(env, update("/topic create پروژه پایتون", 8201), deps);
  assert.equal(created.status, "topic_created");
  assert.equal(created.message_thread_id, 501);
  assert.equal(calls.find(item => item.method === "createForumTopic").params.name, "پروژه پایتون");
  assert.equal(sent.at(-1).threadId, 501);

  const renamed = await handleNativeTelegramUpdate(env, update("/topic rename 501 | پروژه هوش مصنوعی", 8202), deps);
  assert.equal(renamed.status, "topic_renamed");
  assert.deepEqual(calls.find(item => item.method === "editForumTopic").params, {
    chat_id: CHAT_ID,
    message_thread_id: 501,
    name: "پروژه هوش مصنوعی",
  });

  const link = await handleNativeTelegramUpdate(env, update("/topic link 501", 8203), deps);
  assert.equal(link.url, "https://t.me/MR_SIAVASH_EL_AI/501");
  assert.match(sent.at(-1).text, /https:\/\/t\.me\/MR_SIAVASH_EL_AI\/501/);

  const preview = await handleNativeTelegramUpdate(env, update("/topic delete preview 501", 8204), deps);
  assert.equal(preview.status, "topic_delete_previewed");
  assert.equal(preview.expires_in_seconds, 300);
  assert.equal(calls.some(item => item.method === "deleteForumTopic"), false);
  assert.equal(cleanup.length, 0);
  const confirmationPrefix = "/topic delete confirm 501 ";
  const previewText = sent.at(-1).text;
  const previewIndex = previewText.indexOf(confirmationPrefix);
  assert.notEqual(previewIndex, -1);
  const confirmationToken = previewText.slice(previewIndex + confirmationPrefix.length).trim();
  assert.match(confirmationToken, /^[a-f0-9]{32}$/);

  const skippedPreview = await handleNativeTelegramUpdate(
    env,
    update("/topic delete confirm 501 " + "a".repeat(32), 82045),
    deps,
  );
  assert.equal(skippedPreview.status, "topic_delete_confirmation_invalid");
  assert.equal(calls.some(item => item.method === "deleteForumTopic"), false);

  const wrongToken = await handleNativeTelegramUpdate(
    env,
    update("/topic delete confirm 501 " + "b".repeat(32), 82046),
    deps,
  );
  assert.equal(wrongToken.status, "topic_delete_confirmation_invalid");
  assert.equal(calls.some(item => item.method === "deleteForumTopic"), false);

  const deleted = await handleNativeTelegramUpdate(
    env,
    update("/topic delete confirm 501 " + confirmationToken, 8205),
    deps,
  );
  assert.equal(deleted.status, "topic_deleted");
  assert.ok(calls.some(item => item.method === "deleteForumTopic" && item.params.message_thread_id === 501));
  assert.deepEqual(cleanup.map(item => item.sql.match(/DELETE FROM (\w+)/)[1]).sort(), [
    "native_conversation_messages",
    "native_memory_items",
    "native_reminders",
    "native_tasks",
  ]);
  assert.ok(cleanup.every(item => item.values[0] === "owner" && item.values[1] === 501));
  const replay = await handleNativeTelegramUpdate(
    env,
    update("/topic delete confirm 501 " + confirmationToken, 8206),
    deps,
  );
  assert.equal(replay.status, "topic_delete_confirmation_invalid");
  assert.equal(calls.filter(item => item.method === "deleteForumTopic").length, 1);
});

test("public user topic deletion clears only that user's topic archive", async () => {
  const cleanup = [];
  const confirmations = new Map();
  const baseDb = new MemoryD1();
  const env = environment(baseDb);
  env.NATIVE_DB = {
    prepare(sql) {
      if (sql.startsWith("SELECT message_thread_id FROM native_") ||
          sql.startsWith("SELECT confirmation_id FROM native_topic_delete_confirmations") ||
          sql.startsWith("SELECT draft_id FROM native_generation_controls") ||
          sql.startsWith("SELECT update_id FROM native_bot_invite_audit") ||
          sql.startsWith("SELECT update_id, state, lease_until, processed_at FROM native_processed_updates")) {
        return { all: async () => ({ results: [] }) };
      }
      if (sql.startsWith("INSERT INTO native_topic_delete_confirmations")) {
        return {
          values: [],
          bind(...values) { this.values = values; return this; },
          async run() {
            const [confirmationId, scope, chatId, threadId, tokenHash, expiresAt] = this.values;
            confirmations.set(scope + ":" + chatId + ":" + threadId, {
              confirmationId, scope, chatId, threadId, tokenHash, expiresAt,
            });
            return { meta: { changes: 1 } };
          },
        };
      }
      if (sql.startsWith("DELETE FROM native_topic_delete_confirmations")) {
        return {
          values: [],
          bind(...values) { this.values = values; return this; },
          async first() {
            const [scope, chatId, threadId, tokenHash, nowSeconds] = this.values;
            const key = scope + ":" + chatId + ":" + threadId;
            const row = confirmations.get(key);
            if (!row || row.tokenHash !== tokenHash || row.expiresAt <= nowSeconds) return null;
            confirmations.delete(key);
            return { confirmation_id: row.confirmationId };
          },
        };
      }
      if (sql.startsWith("DELETE FROM native_")) {
        return {
          values: [],
          bind(...values) { this.values = values; return this; },
          async run() {
            cleanup.push({ sql, values: this.values });
            return { meta: { changes: 1 } };
          },
        };
      }
      return baseDb.prepare(sql);
    },
  };
  const calls = [];
  const sent = [];
  const userUpdate = (id, text) => ({
    update_id: id,
    message: {
      text,
      from: { id: 987654321 },
      chat: { id: 987654321, type: "private" },
    },
  });
  let nowMs = 1800000000000;
  const deps = {
    now: () => nowMs,
    telegramMethod: async (_env, method, params) => {
      calls.push({ method, params });
      if (method === "getMe") return { has_topics_enabled: true };
      if (method === "deleteForumTopic") return true;
      throw new Error("unexpected Telegram method " + method);
    },
    sendMessage: async (_env, _chatId, text) => sent.push(text),
  };

  const preview = await handleNativeTelegramUpdate(env, userUpdate(8211, "/topic delete preview 707"), deps);
  assert.equal(preview.status, "topic_delete_previewed");
  assert.equal(calls.some(item => item.method === "deleteForumTopic"), false);
  const confirmationPrefix = "/topic delete confirm 707 ";
  const previewText = sent.at(-1);
  const previewIndex = previewText.indexOf(confirmationPrefix);
  assert.notEqual(previewIndex, -1);
  const confirmationToken = previewText.slice(previewIndex + confirmationPrefix.length).trim();
  assert.match(confirmationToken, /^[a-f0-9]{32}$/);

  const noToken = await handleNativeTelegramUpdate(env, userUpdate(82115, "/topic delete confirm 707"), deps);
  assert.equal(noToken.status, "invalid_topic_delete");
  assert.equal(calls.some(item => item.method === "deleteForumTopic"), false);

  nowMs += 301000;
  const expired = await handleNativeTelegramUpdate(
    env,
    userUpdate(82116, "/topic delete confirm 707 " + confirmationToken),
    deps,
  );
  assert.equal(expired.status, "topic_delete_confirmation_invalid");
  assert.equal(calls.some(item => item.method === "deleteForumTopic"), false);

  const freshPreview = await handleNativeTelegramUpdate(env, userUpdate(82117, "/topic delete preview 707"), deps);
  assert.equal(freshPreview.status, "topic_delete_previewed");
  const freshText = sent.at(-1);
  const freshIndex = freshText.indexOf(confirmationPrefix);
  assert.notEqual(freshIndex, -1);
  const freshToken = freshText.slice(freshIndex + confirmationPrefix.length).trim();
  assert.match(freshToken, /^[a-f0-9]{32}$/);

  const deleted = await handleNativeTelegramUpdate(
    env,
    userUpdate(8212, "/topic delete confirm 707 " + freshToken),
    deps,
  );
  assert.equal(deleted.status, "topic_deleted");
  assert.equal(cleanup.length, 1);
  assert.match(cleanup[0].sql, /native_public_conversation_messages/);
  assert.deepEqual(cleanup[0].values, ["user:987654321", 707]);
  assert.equal(calls.some(item => item.method === "deleteForumTopic" && item.params.chat_id === 987654321), true);
});


test("stopped generation authorization requires a private chat, a draft id and a valid thread", () => {
  const valid = {
    stopped_message_generation: {
      chat: { id: CHAT_ID, type: "private" },
      message_thread_id: 101,
      draft_id: 5001,
    },
  };
  assert.deepEqual(authorizeNativeStoppedGeneration(valid), {
    chatId: CHAT_ID,
    messageThreadId: 101,
    draftId: 5001,
  });
  assert.equal(authorizeNativeStoppedGeneration({
    stopped_message_generation: {
      chat: { id: -1001, type: "supergroup" },
      draft_id: 5001,
    },
  }), null);
  assert.equal(authorizeNativeStoppedGeneration({
    stopped_message_generation: {
      chat: { id: CHAT_ID, type: "private" },
      message_thread_id: -1,
      draft_id: 5001,
    },
  }), null);
  assert.equal(authorizeNativeStoppedGeneration({
    stopped_message_generation: {
      chat: { id: CHAT_ID, type: "private" },
      draft_id: 0,
    },
  }), null);
});

test("private topic identifiers are validated and retained by message authorization", () => {
  const defaultTopic = authorizeNativeMessage(update("سلام"), String(OWNER_ID));
  assert.equal(defaultTopic.threadId, 0);
  const topic = authorizeNativeMessage(update("سلام", { message_thread_id: 101 }), String(OWNER_ID));
  assert.equal(topic.threadId, 101);
  assert.equal(authorizeNativeMessage(update("سلام", { message_thread_id: -1 }), String(OWNER_ID)), null);
  assert.equal(authorizeNativeMessage(update("سلام", { message_thread_id: "101" }), String(OWNER_ID)), null);
});

test("owner AI history, Rich replies and drafts remain isolated by private topic", async () => {
  const db = new MemoryD1();
  const inputs = [];
  const deliveries = [];
  const env = environment(db);
  const deps = {
    now: () => 1800000000000,
    runAI: async (_env, _model, input) => {
      inputs.push(input);
      return { response: "پاسخ مربوط به Topic " + inputs.length };
    },
    telegramMethod: async (_env, method, params) => {
      deliveries.push({ method, params });
      return { message_id: 900 + deliveries.length };
    },
  };
  const makeUpdate = (id, text, threadId) => ({
    update_id: id,
    message: {
      text,
      from: { id: OWNER_ID },
      chat: { id: CHAT_ID, type: "private" },
      message_thread_id: threadId,
    },
  });

  assert.equal((await handleNativeTelegramUpdate(env, makeUpdate(8101, "اطلاعات محرمانه Topic A", 101), deps)).status, "replied");
  assert.equal((await handleNativeTelegramUpdate(env, makeUpdate(8102, "اطلاعات محرمانه Topic B", 202), deps)).status, "replied");
  assert.equal((await handleNativeTelegramUpdate(env, makeUpdate(8103, "ادامه گفت‌وگوی Topic A", 101), deps)).status, "replied");

  assert.equal(inputs.length, 3);
  assert.equal(inputs[1].messages.some(item => item.content.includes("اطلاعات محرمانه Topic A")), false);
  assert.equal(inputs[2].messages.some(item => item.content.includes("اطلاعات محرمانه Topic A")), true);
  assert.equal(inputs[2].messages.some(item => item.content.includes("اطلاعات محرمانه Topic B")), false);
  assert.deepEqual(db.messages.map(item => item.message_thread_id), [101, 101, 202, 202, 101, 101]);

  const richMessages = deliveries.filter(item => item.method === "sendRichMessage");
  assert.deepEqual(richMessages.map(item => item.params.message_thread_id), [101, 202, 101]);
});

test("private topic settings are owner-only and require the complete topic schema before enabling", async () => {
  const calls = [];
  const sent = [];
  const env = environment();
  const baseDb = env.NATIVE_DB;
  env.NATIVE_DB = {
    prepare(sql) {
      if (sql.startsWith("SELECT message_thread_id FROM native_") ||
          sql.startsWith("SELECT confirmation_id FROM native_topic_delete_confirmations") ||
          sql.startsWith("SELECT draft_id FROM native_generation_controls") ||
          sql.startsWith("SELECT update_id FROM native_bot_invite_audit") ||
          sql.startsWith("SELECT update_id, state, lease_until, processed_at FROM native_processed_updates")) {
        return { all: async () => ({ results: [] }) };
      }
      return baseDb.prepare(sql);
    },
  };
  let settings = { has_topics_enabled: false, allows_users_to_create_topics: false, has_topic_sidebar: false };
  const result = await handleNativeTelegramUpdate(env, update("/topics on"), {
    telegramMethod: async (_env, method, params) => {
      calls.push({ method, params });
      if (method === "getMe") return { ...settings };
      if (method === "setMySettings") {
        settings = { ...settings, ...params };
        return true;
      }
      throw new Error("unexpected Telegram method " + method);
    },
    sendMessage: async (_env, _chatId, text) => sent.push(text),
  });
  assert.equal(result.status, "topics_enabled");
  const settingCall = calls.find(item => item.method === "setMySettings");
  assert.deepEqual(settingCall.params, {
    has_topics_enabled: true,
    allows_users_to_create_topics: true,
  });
  assert.equal("has_topic_sidebar" in settingCall.params, false);
  assert.match(sent[0], /Sidebar هنوز خاموش است/);
});

test("private topic Sidebar cannot be enabled before Topic Mode and migration readiness", async () => {
  const calls = [];
  const sent = [];
  const env = environment();
  let settings = { has_topics_enabled: false, has_topic_sidebar: false };
  const result = await handleNativeTelegramUpdate(env, update("/topics sidebar on"), {
    telegramMethod: async (_env, method, params) => {
      calls.push({ method, params });
      if (method === "getMe") return { ...settings };
      if (method === "setMySettings") {
        settings = { ...settings, ...params };
        return true;
      }
      throw new Error("unexpected Telegram method " + method);
    },
    sendMessage: async (_env, _chatId, text) => sent.push(text),
  });
  assert.equal(result.status, "topic_sidebar_prerequisite_missing");
  assert.equal(calls.some(item => item.method === "setMySettings"), false);
  assert.match(sent[0], /فقط پس از فعال‌شدن Topic Mode/);
});

test("non-owner cannot change private topic settings", async () => {
  const calls = [];
  const sent = [];
  const result = await handleNativeTelegramUpdate(environment(), {
    update_id: 8881,
    message: {
      text: "/topics on",
      from: { id: 987654321 },
      chat: { id: 987654321, type: "private" },
    },
  }, {
    telegramMethod: async (_env, method) => { calls.push(method); return {}; },
    sendMessage: async (_env, _chatId, text) => sent.push(text),
  });
  assert.equal(result.status, "owner_only");
  assert.deepEqual(calls, []);
  assert.equal(sent.length, 1);
});

test("encrypts conversation payloads and rejects tampering", async () => {
  const encrypted = await encryptConversationPayload("پیام محرمانه", KEY);
  assert.equal(await decryptConversationPayload(encrypted, KEY), "پیام محرمانه");
  const record = JSON.parse(encrypted);
  record.ciphertext[0] ^= 1;
  await assert.rejects(() => decryptConversationPayload(JSON.stringify(record), KEY));
});

test("builds a bounded model context from recent user and assistant turns", () => {
  const history = [];
  for (let i = 0; i < 12; i += 1) {
    history.push({ role: i % 2 ? "assistant" : "user", content: `turn-${i}` });
  }
  const messages = buildAiMessages(history, "current question");
  assert.equal(messages[0].role, "system");
  assert.equal(messages.length, 10);
  assert.equal(messages.at(-1).content, "current question");
  assert.ok(messages.every((item) => item.content.length <= 1600));
});

test("processes an owner message with AI and persists only ciphertext", async () => {
  const db = new MemoryD1();
  const env = environment(db);
  const sent = [];
  let modelInput;
  const result = await handleNativeTelegramUpdate(env, update("سلام، خودت را معرفی کن"), {
    now: () => 1_800_000_000_000,
    sendMessage: async (_env, chatId, text) => sent.push({ chatId, text }),
    runAI: async (_env, _model, input) => {
      modelInput = input;
      return { response: "من دستیار MR_SIAVASH_EL_AI هستم." };
    },
  });
  assert.equal(result.status, "replied");
  assert.equal(sent.length, 1);
  assert.equal(sent[0].chatId, CHAT_ID);
  assert.equal(db.messages.length, 2);
  assert.ok(db.messages.every((item) => !item.payload_ciphertext.includes("سلام")));
  assert.equal(modelInput.messages.at(-1).content, "سلام، خودت را معرفی کن");
});

test("public private-chat users receive AI replies without reading or storing conversation history", async () => {
  const db = new MemoryD1();
  db.messages.push({ owner_scope: "owner", update_id: 400, role: "user", payload_ciphertext: "owner-only-ciphertext", created_at: 10 });
  const sent = [];
  let modelInput;
  const publicUpdate = { update_id: 502, message: { text: "سلام، من کاربر عمومی هستم", from: { id: 987654321 }, chat: { id: 987654321, type: "private" } } };
  const result = await handleNativeTelegramUpdate(environment(db), publicUpdate, {
    now: () => 1_800_000_000_000,
    sendMessage: async (_env, chatId, text) => sent.push({ chatId, text }),
    runAI: async (_env, _model, input) => { modelInput = input; return { response: "پاسخ کاربر عمومی" }; },
  });
  assert.equal(result.status, "replied");
  assert.deepEqual(sent, [{ chatId: 987654321, text: "پاسخ کاربر عمومی" }]);
  assert.equal(modelInput.messages.length, 2);
  assert.equal(modelInput.messages.at(-1).content, "سلام، من کاربر عمومی هستم");
  assert.equal(db.conversationReads, 0);
  assert.equal(db.messages.length, 1);
  assert.equal(db.rates.get("user:987654321").request_count, 1);
  assert.equal(db.rates.get("global").request_count, 1);
});

test("public users can use public commands but cannot invoke owner data commands or group chats", async () => {
  const db = new MemoryD1();
  const sent = [];
  let modelCalls = 0;
  const deps = { runAI: async () => { modelCalls += 1; return { response: "ok" }; }, sendMessage: async (_env, _chatId, text) => sent.push(text) };
  const help = await handleNativeTelegramUpdate(environment(db), { update_id: 510, message: { text: "/help", from: { id: 999 }, chat: { id: 999, type: "private" } } }, deps);
  const ownerCommand = await handleNativeTelegramUpdate(environment(db), { update_id: 511, message: { text: "/tasks", from: { id: 999 }, chat: { id: 999, type: "private" } } }, deps);
  const group = await handleNativeTelegramUpdate(environment(db), { update_id: 512, message: { text: "hello", from: { id: 999 }, chat: { id: -1001, type: "group" } } }, deps);
  assert.equal(help.status, "replied");
  assert.match(sent[0], /\/status/);
  assert.doesNotMatch(sent[0], /\/tasks|\/memory|\/clear/);
  assert.equal(ownerCommand.status, "owner_only");
  assert.equal(group.status, "ignored");
  assert.equal(modelCalls, 0);
  assert.equal(db.messages.length, 0);
});

test("public users have isolated request limits and the service has a global safety cap", async () => {
  const db = new MemoryD1();
  let modelCalls = 0;
  const deps = { runAI: async () => { modelCalls += 1; return { response: "ok" }; }, sendMessage: async () => {} };
  for (let index = 0; index < 8; index += 1) {
    const result = await handleNativeTelegramUpdate(environment(db), { update_id: 600 + index, message: { text: "hello", from: { id: 1001 }, chat: { id: 1001, type: "private" } } }, { ...deps, now: () => 1_800_000_000_000 });
    assert.equal(result.status, "replied");
  }
  const ninth = await handleNativeTelegramUpdate(environment(db), { update_id: 608, message: { text: "hello", from: { id: 1001 }, chat: { id: 1001, type: "private" } } }, { ...deps, now: () => 1_800_000_000_000 });
  assert.equal(ninth.status, "rate_limited");
  const otherUser = await handleNativeTelegramUpdate(environment(db), { update_id: 609, message: { text: "hello", from: { id: 1002 }, chat: { id: 1002, type: "private" } } }, { ...deps, now: () => 1_800_000_000_000 });
  assert.equal(otherUser.status, "replied");
  assert.equal(db.rates.get("user:1001").request_count, 9);
  assert.equal(db.rates.get("user:1002").request_count, 1);
  assert.equal(db.rates.get("global").request_count, 9);
  for (let index = 0; index < 51; index += 1) {
    await handleNativeTelegramUpdate(environment(db), { update_id: 700 + index, message: { text: "hello", from: { id: 2000 + index }, chat: { id: 2000 + index, type: "private" } } }, { ...deps, now: () => 1_800_000_000_000 });
  }
  const overGlobal = await handleNativeTelegramUpdate(environment(db), { update_id: 751, message: { text: "hello", from: { id: 3000 }, chat: { id: 3000, type: "private" } } }, { ...deps, now: () => 1_800_000_000_000 });
  assert.equal(overGlobal.status, "global_rate_limited");
  assert.equal(modelCalls, 60);
});


test("clears only the native owner's encrypted conversation", async () => {
  const db = new MemoryD1();
  db.messages.push(
    { owner_scope: "owner", update_id: 1, role: "user", payload_ciphertext: "x", created_at: 1 },
    { owner_scope: "other", update_id: 2, role: "user", payload_ciphertext: "y", created_at: 1 },
  );
  const sent = [];
  const result = await handleNativeTelegramUpdate(environment(db), update("/clear"), {
    sendMessage: async (_env, _chatId, text) => sent.push(text),
  });
  assert.equal(result.status, "cleared");
  assert.deepEqual(db.messages.map((item) => item.owner_scope), ["other"]);
  assert.match(sent[0], /پاک شد/);
});

test("replays the saved assistant response for a duplicate update without another AI call", async () => {
  const db = new MemoryD1();
  const env = environment(db);
  const sent = [];
  let modelCalls = 0;
  const deps = {
    sendMessage: async (_env, _chatId, text) => sent.push(text),
    runAI: async () => {
      modelCalls += 1;
      return { response: "پاسخ ذخیره‌شده" };
    },
  };
  const sameUpdate = update("پرسش تکرارشونده");
  assert.equal((await handleNativeTelegramUpdate(env, sameUpdate, deps)).status, "replied");
  assert.equal((await handleNativeTelegramUpdate(env, sameUpdate, deps)).status, "replayed");
  assert.equal(modelCalls, 1);
  assert.deepEqual(sent, ["پاسخ ذخیره‌شده", "پاسخ ذخیره‌شده"]);
  assert.equal(db.messages.length, 2);
});

test("does not persist a fabricated assistant response when AI fails", async () => {
  const db = new MemoryD1();
  const sent = [];
  const result = await handleNativeTelegramUpdate(environment(db), update("یک پرسش"), {
    sendMessage: async (_env, _chatId, text) => sent.push(text),
    runAI: async () => { throw new Error("provider unavailable"); },
  });
  assert.equal(result.status, "ai_unavailable");
  assert.equal(db.messages.length, 0);
  assert.match(sent[0], /فعلاً در دسترس نیست/);
});


test("native Telegram sender uses manual redirects and sends a successful reply", async () => {
  const env = environment();
  env.TELEGRAM_BOT_TOKEN = "123456:abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMN_123456";
  const originalFetch = globalThis.fetch;
  const calls = [];

  globalThis.fetch = async (input, init) => {
    calls.push({ url: String(input), method: init?.method, redirect: init?.redirect });
    return Response.json({ ok: true, result: { message_id: 1 } }, { status: 200 });
  };

  let result;
  try {
    result = await handleNativeTelegramUpdate(env, update("/help"));
  } finally {
    globalThis.fetch = originalFetch;
  }

  assert.equal(result.status, "replied");
  assert.equal(calls.length, 1);
  assert.ok(calls[0].url.endsWith("/sendMessage"));
  assert.equal(calls[0].method, "POST");
  assert.equal(calls[0].redirect, "manual");
});

test("native Telegram sender rejects redirects without following or forwarding credentials", async () => {
  const env = environment();
  env.TELEGRAM_BOT_TOKEN = "123456:abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMN_123456";
  const originalFetch = globalThis.fetch;
  const calls = [];

  globalThis.fetch = async (input, init) => {
    calls.push({ url: String(input), redirect: init?.redirect });
    return new Response(null, {
      status: 302,
      headers: { location: "https://example.invalid/redirect-target" },
    });
  };

  try {
    await assert.rejects(
      () => handleNativeTelegramUpdate(env, update("/help")),
      /telegram_redirect_rejected/,
    );
  } finally {
    globalThis.fetch = originalFetch;
  }

  assert.equal(calls.length, 1);
  assert.equal(calls[0].redirect, "manual");
  assert.ok(calls[0].url.includes("/bot123456:"));
});


test("authorizes bounded public inline queries without private chat or owner memory", () => {
  const parsed = authorizeNativeInlineQuery({
    update_id: 590,
    inline_query: {
      id: "inline-query-590",
      from: { id: 987654321, username: "ignored" },
      query: "سلام دنیا",
      offset: "",
      chat_type: "group",
      location: { latitude: 51, longitude: 9 },
    },
  });
  assert.deepEqual(parsed, {
    queryId: "inline-query-590",
    userId: 987654321,
    query: "سلام دنیا",
    offset: "",
  });
  assert.equal(authorizeNativeInlineQuery({ inline_query: { ...{id:"bad"}, from:{id:1}, query:"x".repeat(257) } }), null);
  assert.equal(authorizeNativeInlineQuery({ inline_query: { id:"bad", from:{id:0}, query:"x" } }), null);
});


test("answers inline text queries without reading or persisting private conversation history", async () => {
  const db = new MemoryD1();
  const env = environment(db);
  const answers = [];
  const result = await handleNativeTelegramUpdate(env, {
    update_id: 591,
    inline_query: {
      id: "inline-query-591",
      from: { id: 987654321 },
      query: "  سلام دنیا  ",
      offset: "",
    },
  }, {
    answerInlineQuery: async (_env, payload) => answers.push(payload),
  });
  assert.deepEqual(result, { status: "inline_answered", result_count: 2 });
  assert.equal(answers.length, 1);
  assert.equal(answers[0].inline_query_id, "inline-query-591");
  assert.equal(answers[0].cache_time, 0);
  assert.equal(answers[0].is_personal, true);
  assert.equal(answers[0].results[0].input_message_content.message_text, "سلام دنیا");
  assert.equal(answers[0].results[1].input_message_content.message_text, "«سلام دنیا»");
  assert.equal(db.conversationReads, 0);
  assert.equal(db.messages.length, 0);
});


test("authorizes audio and voice attachments only in the owner's private chat", () => {
  for (const field of ["audio", "voice"]) {
    const accepted = authorizeNativeMessage(
      update(undefined, { [field]: { file_id: "private-audio-file", file_size: 100 } }),
      String(OWNER_ID),
    );
    assert.equal(accepted?.isOwner, true);
    assert.equal(accepted?.chatId, CHAT_ID);

    const rejected = authorizeNativeMessage({
      update_id: 504,
      message: {
        from: { id: OWNER_ID + 1 },
        chat: { id: OWNER_ID + 1, type: "private" },
        [field]: { file_id: "private-audio-file", file_size: 100 },
      },
    }, String(OWNER_ID));
    assert.equal(rejected?.isOwner, false);
  }
  assert.equal(authorizeNativeMessage(update(undefined, {
    audio: { file_id: "one" },
    voice: { file_id: "two" },
  }), String(OWNER_ID)), null);
});


test("Bot API 10.5 rich ephemeral edit accepts rich_message instead of text", async () => {
  const calls = [];
  const target = { chatId: 12345, receiverUserId: 12345, ephemeralMessageId: 91 };
  await editNativeEphemeralMessageText(environment(), target, undefined, {
    richMessage: { html: "<p>نسخهٔ جدید</p>", is_rtl: true },
    replyMarkup: { inline_keyboard: [[{ text: "بازگشت", callback_data: "elai:menu" }]] },
  }, {
    telegramMethod: async (_env, method, params) => { calls.push({ method, params }); return true; },
  });
  assert.equal(calls[0].method, "editEphemeralMessageText");
  assert.equal(calls[0].params.rich_message.html, "<p>نسخهٔ جدید</p>");
  assert.equal(Object.hasOwn(calls[0].params, "text"), false);
  await assert.rejects(
    editNativeEphemeralMessageText(environment(), target, "", {}, {
      telegramMethod: async () => true,
    }),
    /ephemeral_message_text_invalid/,
  );
});

test("editNativeWidgetData edits per-message chat/public state in chat and inline contexts", async () => {
  const calls = [];
  const telegramMethod = async (_env, method, params) => { calls.push({ method, params }); return true; };

  await editNativeWidgetData(environment(), { chatId: -10012345, messageId: 71 }, {
    chatData: { current: "A", revision: 3 },
    publicData: "",
  }, { telegramMethod });
  await editNativeWidgetData(environment(), { inlineMessageId: "AAEAAAGInlineWidgetMessage" }, {
    publicData: JSON.stringify({ score: 12, revision: 4 }),
  }, { telegramMethod });

  assert.equal(calls.length, 2);
  assert.equal(calls[0].method, "editMessageWidgetData");
  assert.deepEqual(calls[0].params, {
    chat_id: -10012345,
    message_id: 71,
    chat_data: JSON.stringify({ current: "A", revision: 3 }),
    public_data: "",
  });
  assert.deepEqual(calls[1].params, {
    inline_message_id: "AAEAAAGInlineWidgetMessage",
    public_data: JSON.stringify({ score: 12, revision: 4 }),
  });
  await assert.rejects(
    editNativeWidgetData(environment(), { chatId: 12345, messageId: 2 }, {
      publicData: "x".repeat(1025),
    }, { telegramMethod }),
    /widget_public_data_too_large/,
  );
  await assert.rejects(
    editNativeWidgetData(environment(), {
      chatId: 12345, messageId: 2, inlineMessageId: "AAEAAAGInlineWidgetMessage",
    }, { chatData: "x" }, { telegramMethod }),
    /widget_edit_target_ambiguous/,
  );
});

test("Shared Widget query uses stateless public data and never reads private conversation", async () => {
  const calls = [];
  const db = new MemoryD1();
  db.messages.push({
    owner_scope: "owner", update_id: 1, role: "user",
    payload_ciphertext: "private-owner-data", created_at: 1800000000,
  });
  const result = await handleNativeTelegramUpdate(environment(db), {
    update_id: 9201,
    shared_widget_query: {
      id: "shared-query-1",
      widget_id: "1234567890123456789",
      from: { id: 987654321, first_name: "Guest", username: "guest_user" },
      type: { type: "data" },
      data: "stats",
    },
  }, {
    telegramMethod: async (_env, method, params) => { calls.push({ method, params }); return true; },
  });

  assert.deepEqual(authorizeNativeSharedWidgetQuery({
    shared_widget_query: {
      id: "shared-query-accepted",
      widget_id: "widget-12345678",
      from: { id: 987654321 },
      type: { type: "data" },
      data: "profile",
    },
  })?.action, "profile");
  assert.equal(result.status, "shared_widget_answered");
  assert.equal(db.conversationReads, 0);
  assert.equal(calls.length, 1);
  assert.equal(calls[0].method, "answerWidgetQuery");
  assert.equal(calls[0].params.widget_query_id, "shared-query-1");
  const answer = JSON.parse(calls[0].params.data);
  assert.match(answer.lines.join(" "), /گفت‌وگوی خصوصی/);
  assert.doesNotMatch(calls[0].params.data, /private-owner-data/);

  const unsupported = await handleNativeTelegramUpdate(environment(), {
    shared_widget_query: {
      id: "shared-query-signing",
      widget_id: "widget-12345678",
      from: { id: 987654321 },
      type: { type: "sign_data" },
      data: "wallet",
    },
  }, {
    telegramMethod: async (_env, method, params) => { calls.push({ method, params }); return true; },
  });
  assert.equal(unsupported.status, "shared_widget_answered");
  assert.equal(calls.length, 2);
  assert.equal(calls[1].method, "answerWidgetQuery");
  assert.match(JSON.parse(calls[1].params.data).title, /درخواست فعال نیست/);
});

test("owner can create, resend and edit a Shared Widget through Bot API methods", async () => {
  const calls = [];
  const sent = [];
  const env = environment();
  env.TELEGRAM_BOT_TOKEN = "123456:abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMN_123456";
  env.TELEGRAM_WEBHOOK_SECRET = "x".repeat(32);
  env.TELEGRAM_WEBHOOK_URL = "https://elai-test.example/telegram/webhook";
  const allowed = ["message", "inline_query", "callback_query", "widget_query", "shared_widget_query", "stopped_message_generation"];
  const deps = {
    telegramMethod: async (_env, method, params) => {
      calls.push({ method, params });
      if (method === "getWebhookInfo") return { url: env.TELEGRAM_WEBHOOK_URL, allowed_updates: allowed };
      if (method === "sendWidget") return { message_id: 80, widget: { id: "1234567890123456789" } };
      return true;
    },
    sendMessage: async (_env, _chatId, text) => sent.push(text),
  };

  const created = await handleNativeTelegramUpdate(env, update("/sharedwidget create"), deps);
  const resent = await handleNativeTelegramUpdate(env, update("/sharedwidget send 1234567890123456789"), deps);
  const edited = await handleNativeTelegramUpdate(env, update("/sharedwidget data 1234567890123456789 | وضعیت عمومی"), deps);

  assert.equal(created.status, "shared_widget_created");
  assert.equal(resent.status, "shared_widget_sent");
  assert.equal(edited.status, "shared_widget_data_updated");
  assert.deepEqual(
    calls.filter(item => ["sendWidget", "sendSharedWidget", "editSharedWidgetData"].includes(item.method)).map(item => item.method),
    ["sendWidget", "sendSharedWidget", "editSharedWidgetData"],
  );
  const first = calls.find(item => item.method === "sendWidget");
  assert.equal(first.params.is_shared, true);
  assert.equal(first.params.allow_queries, true);
  assert.equal(calls.find(item => item.method === "sendSharedWidget").params.widget_id, "1234567890123456789");
  assert.equal(calls.find(item => item.method === "editSharedWidgetData").params.widget_id, "1234567890123456789");
  assert.equal(JSON.parse(calls.find(item => item.method === "editSharedWidgetData").params.public_data).message, "وضعیت عمومی");
  assert.ok(sent.length >= 3);
});

test("Shared Widget edits reject stale revisions, recover failed sync, and archive safely", async () => {
  const calls = [];
  const sent = [];
  const env = environment();
  env.TELEGRAM_BOT_TOKEN = "123456:abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMN_123456";
  env.TELEGRAM_WEBHOOK_SECRET = "x".repeat(32);
  env.TELEGRAM_WEBHOOK_URL = "https://elai-test.example/telegram/webhook";
  const allowed = ["message", "inline_query", "callback_query", "widget_query", "shared_widget_query", "stopped_message_generation"];
  let failEdit = false;
  let clock = 1800000000000;
  const deps = {
    now: () => clock,
    telegramMethod: async (_env, method, params) => {
      calls.push({ method, params });
      if (method === "getWebhookInfo") return { url: env.TELEGRAM_WEBHOOK_URL, allowed_updates: allowed };
      if (method === "sendWidget") return { message_id: 81, widget: { id: "widget-lifecycle-123" } };
      if (method === "editSharedWidgetData" && failEdit) return false;
      return true;
    },
    sendMessage: async (_env, _chatId, text) => sent.push(text),
  };

  const created = await handleNativeTelegramUpdate(env, update("/sharedwidget create"), deps);
  assert.equal(created.status, "shared_widget_created");

  const stale = await handleNativeTelegramUpdate(env,
    update("/sharedwidget data widget-lifecycle-123 0 | stale"), deps);
  assert.equal(stale.status, "invalid_shared_widget_data");

  const firstEdit = await handleNativeTelegramUpdate(env,
    update("/sharedwidget data widget-lifecycle-123 1 | revision two"), deps);
  assert.equal(firstEdit.status, "shared_widget_data_updated");

  const staleRevision = await handleNativeTelegramUpdate(env,
    update("/sharedwidget data widget-lifecycle-123 1 | overwrite"), deps);
  assert.equal(staleRevision.status, "shared_widget_revision_conflict");

  clock += 1000;
  failEdit = true;
  const failedEdit = await handleNativeTelegramUpdate(env,
    update("/sharedwidget data widget-lifecycle-123 2 | revision three"), deps);
  assert.equal(failedEdit.status, "shared_widget_sync_pending");

  const pending = env.NATIVE_DB.sharedWidgets.get("widget-lifecycle-123");
  assert.equal(pending.status, "sync_pending");
  assert.equal(pending.revision, 2);
  assert.equal(pending.pending_revision, 3);

  failEdit = false;
  const recovered = await handleNativeTelegramUpdate(env,
    update("/sharedwidget retry widget-lifecycle-123"), deps);
  assert.equal(recovered.status, "shared_widget_recovered");
  assert.equal(env.NATIVE_DB.sharedWidgets.get("widget-lifecycle-123").revision, 3);

  const archived = await handleNativeTelegramUpdate(env,
    update("/sharedwidget archive widget-lifecycle-123"), deps);
  assert.equal(archived.status, "shared_widget_status_updated");
  const blockedSend = await handleNativeTelegramUpdate(env,
    update("/sharedwidget send widget-lifecycle-123"), deps);
  assert.equal(blockedSend.status, "shared_widget_not_sendable");

  const restored = await handleNativeTelegramUpdate(env,
    update("/sharedwidget restore widget-lifecycle-123"), deps);
  assert.equal(restored.status, "shared_widget_status_updated");
  const sentAgain = await handleNativeTelegramUpdate(env,
    update("/sharedwidget send widget-lifecycle-123"), deps);
  assert.equal(sentAgain.status, "shared_widget_sent");

  const list = await handleNativeTelegramUpdate(env, update("/sharedwidget list"), deps);
  assert.equal(list.status, "shared_widget_listed");
  assert.ok(sent.length >= 8);
  assert.equal(calls.filter(item => item.method === "editSharedWidgetData").length, 3);
});

test("media poll parser accepts InputPollOption media and Bot API poll-level media", () => {
  const parsed = parseNativePollCommand("/quizmedia " + JSON.stringify({
    question: "کدام گزینه درست است؟",
    question_parse_mode: "HTML",
    options: [
      { text: "گزینهٔ عکس", media: { type: "photo", media: "telegram-photo-file-id" } },
      { text: "گزینهٔ لینک", media: { type: "link", url: "https://example.test/reference" } },
    ],
    media: { type: "photo", media: "telegram-question-photo-id" },
    explanation: "پاسخ با بررسی منبع مشخص می‌شود.",
    explanation_media: { type: "video", media: "telegram-explanation-video-id", duration: 18 },
    description: "آزمون چندرسانه‌ای",
    correct_option_ids: [1],
    is_anonymous: false,
    allows_multiple_answers: false,
    open_period: 300,
  }));
  assert.equal(parsed.type, "quiz");
  assert.deepEqual(parsed.correctOptionIds, [1]);
  assert.equal(parsed.question_parse_mode, "HTML");
  assert.equal(parsed.options[0].media.media, "telegram-photo-file-id");
  assert.equal(parsed.options[1].media.url, "https://example.test/reference");
  assert.equal(parsed.media.media, "telegram-question-photo-id");
  assert.equal(parsed.explanation_media.duration, 18);
  assert.equal(parsed.open_period, 300);

  const regular = parseNativePollCommand("/pollmedia " + JSON.stringify({
    question: "رأی‌گیری",
    options: [{ text: "بله" }, { text: "خیر" }],
    allows_multiple_answers: true,
  }));
  assert.equal(regular.type, "regular");
  assert.equal(regular.allows_multiple_answers, true);
});

test("media poll parser rejects invalid correct answers, file URLs and oversized payload options", () => {
  assert.throws(() => parseNativePollCommand("/quizmedia " + JSON.stringify({
    question: "پرسش",
    options: [{ text: "الف" }, { text: "ب" }],
    correct_option_ids: [1, 1],
  })), /شناسه‌های پاسخ درست/);
  assert.throws(() => parseNativePollCommand("/pollmedia " + JSON.stringify({
    question: "پرسش",
    options: [
      { text: "الف", media: { type: "photo", media: "https://example.test/image.jpg" } },
      { text: "ب" },
    ],
  })), /شناسه فایل رسانه/);
  assert.throws(() => parseNativePollCommand("/quizmedia " + JSON.stringify({
    question: "پرسش",
    options: [{ text: "الف" }, { text: "ب" }],
  })), /correct_option_ids/);
});

test("media poll delivery sends normalized InputPollOption objects once per Telegram update", async () => {
  class PollMemoryD1 {
    constructor() { this.rows = new Map(); }
    prepare(sql) {
      const db = this;
      return {
        values: [],
        bind(...values) { this.values = values; return this; },
        async run() {
          if (sql.startsWith("INSERT OR IGNORE INTO native_poll_deliveries")) {
            const [updateId, ownerScope, digest, createdAt, updatedAt] = this.values;
            if (!db.rows.has(updateId)) {
              db.rows.set(updateId, {
                owner_scope: ownerScope, payload_digest: digest, status: "pending",
                message_id: null, failure_reason: null, created_at: createdAt, updated_at: updatedAt,
              });
            }
            return { meta: { changes: 1 } };
          }
          if (sql.includes("SET status = 'sending'")) {
            const [updatedAt, updateId, ownerScope, digest] = this.values;
            const row = db.rows.get(updateId);
            if (!row || row.owner_scope !== ownerScope || row.payload_digest !== digest || row.status !== "pending") {
              return { meta: { changes: 0 } };
            }
            row.status = "sending"; row.updated_at = updatedAt;
            return { meta: { changes: 1 } };
          }
          if (sql.includes("SET status = 'sent'")) {
            const [messageId, updatedAt, updateId, ownerScope, digest] = this.values;
            const row = db.rows.get(updateId);
            if (!row || row.owner_scope !== ownerScope || row.payload_digest !== digest || row.status !== "sending") {
              return { meta: { changes: 0 } };
            }
            row.status = "sent"; row.message_id = messageId; row.updated_at = updatedAt;
            return { meta: { changes: 1 } };
          }
          if (sql.includes("SET status = 'failed'")) {
            const [reason, updatedAt, updateId, ownerScope, digest] = this.values;
            const row = db.rows.get(updateId);
            if (!row || row.owner_scope !== ownerScope || row.payload_digest !== digest || row.status !== "sending") {
              return { meta: { changes: 0 } };
            }
            row.status = "failed"; row.failure_reason = reason; row.updated_at = updatedAt;
            return { meta: { changes: 1 } };
          }
          throw new Error("unexpected poll DB write: " + sql);
        },
        async first() {
          if (sql.includes("SELECT owner_scope, payload_digest, status, message_id, failure_reason FROM native_poll_deliveries")) {
            const row = db.rows.get(this.values[0]);
            return row ? { ...row } : null;
          }
          throw new Error("unexpected poll DB read: " + sql);
        },
      };
    }
  }

  const env = environment(new PollMemoryD1());
  const deliveries = [];
  const pollUpdate = update("/quizmedia " + JSON.stringify({
    question: "پرسش تصویری",
    options: [
      { text: "گزینهٔ اول", media: { type: "photo", media: "telegram-option-1-photo" } },
      { text: "گزینهٔ دوم", media: { type: "link", url: "https://example.test/answer" } },
    ],
    media: { type: "photo", media: "telegram-poll-question-photo" },
    explanation: "توضیح پاسخ",
    correct_option_ids: [1],
  }));
  const deps = {
    now: () => 1_800_000_000_000,
    sendPoll: async (_env, payload) => { deliveries.push(payload); return { message_id: 321 }; },
    sendMessage: async () => true,
  };

  const first = await handleNativeTelegramUpdate(env, pollUpdate, deps);
  const duplicate = await handleNativeTelegramUpdate(env, pollUpdate, deps);
  assert.equal(first.status, "poll_created");
  assert.equal(duplicate.status, "already_delivered");
  assert.equal(deliveries.length, 1);
  assert.equal(deliveries[0].type, "quiz");
  assert.deepEqual(deliveries[0].correct_option_ids, [1]);
  assert.deepEqual(deliveries[0].options[0], {
    text: "گزینهٔ اول",
    media: { type: "photo", media: "telegram-option-1-photo" },
  });
  assert.equal(deliveries[0].media.media, "telegram-poll-question-photo");
});


test("owner /app returns a secure HTTPS Mini App keyboard button", async () => {
  const env = environment();
  env.TELEGRAM_WEBHOOK_URL = "https://elai-edge.example/telegram/webhook";
  let sentMessage;
  const result = await handleNativeTelegramUpdate(env, update("/app"), {
    sendMessage: async (_env, chatId, text, replyMarkup) => {
      sentMessage = { chatId, text, replyMarkup };
    },
  });
  assert.equal(result.status, "miniapp_launch_sent");
  assert.equal(sentMessage.chatId, CHAT_ID);
  const button = sentMessage.replyMarkup.keyboard[0][0];
  assert.equal(button.text, "باز کردن فضای کاری MR_SIAVASH_EL_AI");
  assert.equal(button.web_app.url, "https://elai-edge.example/miniapp");
  assert.equal(sentMessage.replyMarkup.one_time_keyboard, true);
});

test("Mini App web_app_data is routed through normal private command authorization", async () => {
  const sent = [];
  const result = await handleNativeTelegramUpdate(environment(), update(undefined, {
    web_app_data: { data: "/help" },
  }), {
    sendMessage: async (_env, _chatId, text) => sent.push(text),
  });
  assert.equal(result.status, "replied");
  assert.equal(sent.length, 1);
  assert.match(sent[0], /دستورهای عمومی/);
});


test("ephemeral Live Photo media edits require both Telegram media file identifiers", async () => {
  const calls = [];
  const target = { chatId: 12345, receiverUserId: 12345, ephemeralMessageId: 98 };
  await editNativeEphemeralMessageMedia(environment(), target, {
    type: "live_photo",
    media: "telegram-live-photo-id",
    photo: "telegram-live-photo-still-id",
    caption: "لحظه",
  }, {}, {
    telegramMethod: async (_env, method, params) => { calls.push({ method, params }); return true; },
  });
  assert.equal(calls[0].method, "editEphemeralMessageMedia");
  assert.deepEqual(calls[0].params.media, {
    type: "live_photo",
    media: "telegram-live-photo-id",
    photo: "telegram-live-photo-still-id",
    caption: "لحظه",
  });

  await assert.rejects(
    editNativeEphemeralMessageMedia(environment(), target, {
      type: "live_photo",
      media: "telegram-live-photo-id",
    }, {}, { telegramMethod: async () => true }),
    /ephemeral_media_file_id_invalid/,
  );
  await assert.rejects(
    editNativeEphemeralMessageMedia(environment(), target, {
      type: "live_photo",
      media: "telegram-live-photo-id",
      photo: "https://example.invalid/live-photo.jpg",
    }, {}, { telegramMethod: async () => true }),
    /ephemeral_media_file_id_invalid/,
  );
});

test("ephemeral location sends validate Bot API accuracy and heading bounds", async () => {
  const calls = [];
  await sendNativeEphemeralMedia(environment(), {
    callbackQueryId: "location-callback",
  }, {
    type: "location",
    latitude: 52.52,
    longitude: 13.405,
    horizontalAccuracy: 10,
    heading: 360,
    proximityAlertRadius: 1000,
  }, {
    telegramMethod: async (_env, method, params) => { calls.push({ method, params }); return true; },
  });

  assert.equal(calls[0].method, "sendLocation");
  assert.equal(calls[0].params.horizontal_accuracy, 10);
  assert.equal(calls[0].params.heading, 360);
  assert.equal(calls[0].params.proximity_alert_radius, 1000);

  await assert.rejects(
    sendNativeEphemeralMedia(environment(), { callbackQueryId: "bad-heading" }, {
      type: "location",
      latitude: 52.52,
      longitude: 13.405,
      heading: 361,
    }, { telegramMethod: async () => true }),
    /ephemeral_location_option_invalid/,
  );
  await assert.rejects(
    sendNativeEphemeralMedia(environment(), { callbackQueryId: "bad-accuracy" }, {
      type: "location",
      latitude: 52.52,
      longitude: 13.405,
      horizontalAccuracy: 1501,
    }, { telegramMethod: async () => true }),
    /ephemeral_location_option_invalid/,
  );
});


test("Widget background queries with no data are answered within the query lifecycle", async () => {
  const calls = [];
  const query = {
    update_id: 9301,
    widget_query: {
      id: "widget-background-query",
      from: { id: 987654321, first_name: "Guest" },
      chat: { id: 987654321, type: "private" },
      message_id: 901,
      data: "telegram",
    },
  };
  assert.equal(authorizeNativeWidgetQuery(query)?.action, "telegram");
  const result = await handleNativeTelegramUpdate(environment(), query, {
    telegramMethod: async (_env, method, params) => { calls.push({ method, params }); return true; },
  });
  assert.equal(result.status, "widget_answered");
  assert.equal(calls.length, 1);
  assert.equal(calls[0].method, "answerWidgetQuery");
  assert.equal(calls[0].params.widget_query_id, "widget-background-query");
  assert.ok(calls[0].params.data.length > 0);
});

test("SharedWidgetQuery rejects missing, empty, and oversized data fields", () => {
  const base = {
    id: "shared-query-validation",
    widget_id: "widget-12345678",
    from: { id: 987654321 },
    type: { type: "data" },
  };
  for (const data of [undefined, "", "x".repeat(65)]) {
    const query = { ...base };
    if (data !== undefined) query.data = data;
    assert.equal(authorizeNativeSharedWidgetQuery({ shared_widget_query: query }), null);
  }
  assert.equal(authorizeNativeSharedWidgetQuery({
    shared_widget_query: { ...base, data: "valid-data" },
  })?.action, "valid-data");
});

test("Shared Widget data, wallet-signature and transaction queries receive bounded stateless answers", async () => {
  const db = new MemoryD1();
  db.messages.push({
    owner_scope: "owner", update_id: 1, role: "user",
    payload_ciphertext: "private-owner-data", created_at: 1800000000,
  });
  const calls = [];
  const updates = [
    {
      id: "shared-data-query",
      type: { type: "data" },
      data: "public",
    },
    {
      id: "shared-sign-data",
      type: { type: "sign_data" },
      data: JSON.stringify({ payload: "do-not-process" }),
    },
    {
      id: "shared-sent-transaction",
      type: { type: "sent_transaction" },
      data: "transaction-event",
    },
  ];
  for (const [index, item] of updates.entries()) {
    const updatePayload = {
      update_id: 9310 + index,
      shared_widget_query: {
        ...item,
        widget_id: "shared-widget-identifier",
        from: { id: 987654321, first_name: "Guest" },
      },
    };
    assert.ok(authorizeNativeSharedWidgetQuery(updatePayload));
    const result = await handleNativeTelegramUpdate(environment(db), updatePayload, {
      telegramMethod: async (_env, method, params) => { calls.push({ method, params }); return true; },
    });
    assert.equal(result.status, "shared_widget_answered");
  }
  assert.equal(calls.length, 3);
  assert.ok(calls.every(call => call.method === "answerWidgetQuery"));
  assert.ok(calls.every(call => new TextEncoder().encode(call.params.data).byteLength <= 1024));
  assert.equal(db.conversationReads, 0);
  assert.equal(calls.some(call => call.params.data.includes("private-owner-data")), false);
  assert.match(JSON.parse(calls[1].params.data).title, /درخواست فعال نیست/);
  assert.match(JSON.parse(calls[2].params.data).title, /درخواست فعال نیست/);
});

test("native poll parser accepts the official one-to-twelve option range", () => {
  const oneOption = parseNativePollCommand("/pollmedia " + JSON.stringify({
    question: "یک گزینه‌ای",
    options: [{ text: "گزینهٔ واحد" }],
  }));
  assert.equal(oneOption.options.length, 1);
  const twelveOptions = parseNativePollCommand("/poll " + "پرسش | " +
    Array.from({ length: 12 }, (_, index) => "گزینه " + (index + 1)).join(" ; "));
  assert.equal(twelveOptions.options.length, 12);
});


test("ephemeral media send maps only parameters supported by each Bot API method", async () => {
  const calls = [];
  const telegramMethod = async (_env, method, params) => {
    calls.push({ method, params });
    return { message_id: calls.length };
  };

  await sendNativeEphemeralMedia(environment(), { callbackQueryId: "voice-callback" }, {
    type: "voice",
    fileId: "telegram-voice-file",
    caption: "یادداشت صوتی",
    parseMode: "HTML",
    duration: 12,
  }, { telegramMethod });

  await sendNativeEphemeralMedia(environment(), { callbackQueryId: "video-callback" }, {
    type: "video",
    fileId: "telegram-video-file",
    caption: "ویدیو",
    showCaptionAboveMedia: true,
    hasSpoiler: true,
    supportsStreaming: true,
    width: 1280,
    height: 720,
    duration: 42,
    cover: "telegram-video-cover-file",
    startTimestamp: 4,
  }, { telegramMethod });

  await sendNativeEphemeralMedia(environment(), { callbackQueryId: "document-callback" }, {
    type: "document",
    fileId: "telegram-document-file",
    disableContentTypeDetection: true,
  }, { telegramMethod });

  await sendNativeEphemeralMedia(environment(), { callbackQueryId: "audio-callback" }, {
    type: "audio",
    fileId: "telegram-audio-file",
    title: "عنوان فایل",
    performer: "EL_AI",
    duration: 90,
    caption: "فایل صوتی",
  }, { telegramMethod });

  assert.deepEqual(calls.map(call => call.method), [
    "sendVoice", "sendVideo", "sendDocument", "sendAudio",
  ]);
  assert.equal(calls[0].params.voice, "telegram-voice-file");
  assert.equal(calls[0].params.caption, "یادداشت صوتی");
  assert.equal(calls[0].params.duration, 12);
  assert.equal(calls[1].params.supports_streaming, true);
  assert.equal(calls[1].params.show_caption_above_media, true);
  assert.equal(calls[1].params.has_spoiler, true);
  assert.equal(calls[1].params.cover, "telegram-video-cover-file");
  assert.equal(calls[1].params.start_timestamp, 4);
  assert.equal(calls[2].params.disable_content_type_detection, true);
  assert.equal(calls[3].params.title, "عنوان فایل");
  assert.equal(calls[3].params.performer, "EL_AI");
});

test("ephemeral media rejects fields unsupported by the selected send method", async () => {
  const telegramMethod = async () => true;
  await assert.rejects(
    sendNativeEphemeralMedia(environment(), { callbackQueryId: "sticker-caption" }, {
      type: "sticker",
      fileId: "telegram-sticker-file",
      caption: "این متد کپشن ندارد",
    }, { telegramMethod }),
    /ephemeral_media_caption_invalid/,
  );
  await assert.rejects(
    sendNativeEphemeralMedia(environment(), { callbackQueryId: "location-caption" }, {
      type: "location",
      latitude: 52.52,
      longitude: 13.405,
      caption: "این متد کپشن ندارد",
    }, { telegramMethod }),
    /ephemeral_media_caption_invalid/,
  );
  await assert.rejects(
    sendNativeEphemeralMedia(environment(), { callbackQueryId: "video-note-caption" }, {
      type: "video_note",
      fileId: "telegram-video-note-file",
      caption: "این متد کپشن ندارد",
    }, { telegramMethod }),
    /ephemeral_media_caption_invalid/,
  );
  await assert.rejects(
    sendNativeEphemeralMedia(environment(), { callbackQueryId: "bad-audio-title" }, {
      type: "voice",
      fileId: "telegram-voice-file",
      title: "عنوان فقط برای sendAudio است",
    }, { telegramMethod }),
    /ephemeral_audio_metadata_invalid/,
  );
});

test("ephemeral locations use live_period zero and venues preserve official optional fields", async () => {
  const calls = [];
  const telegramMethod = async (_env, method, params) => {
    calls.push({ method, params });
    return true;
  };

  await sendNativeEphemeralMedia(environment(), { callbackQueryId: "live-location" }, {
    type: "location",
    latitude: 52.52,
    longitude: 13.405,
    livePeriod: 0,
    horizontalAccuracy: 12,
    heading: 120,
    proximityAlertRadius: 500,
  }, { telegramMethod });

  await sendNativeEphemeralMedia(environment(), { callbackQueryId: "venue-location" }, {
    type: "venue",
    latitude: 52.52,
    longitude: 13.405,
    title: "Test Venue",
    address: "1 Test Street",
    foursquare_id: "fsq-123",
    foursquare_type: "building",
    google_place_id: "google-place-123",
    google_place_type: "point_of_interest",
  }, { telegramMethod });

  assert.equal(calls[0].method, "sendLocation");
  assert.equal(calls[0].params.live_period, 0);
  assert.equal(calls[0].params.horizontal_accuracy, 12);
  assert.equal(calls[0].params.heading, 120);
  assert.equal(calls[0].params.proximity_alert_radius, 500);
  assert.equal(calls[1].method, "sendVenue");
  assert.equal(calls[1].params.foursquare_id, "fsq-123");
  assert.equal(calls[1].params.google_place_id, "google-place-123");

  await assert.rejects(
    sendNativeEphemeralMedia(environment(), { callbackQueryId: "bad-live-period" }, {
      type: "location",
      latitude: 52.52,
      longitude: 13.405,
      livePeriod: 3600,
    }, { telegramMethod }),
    /ephemeral_location_live_period_invalid/,
  );
});


test("ephemeral media delivery rejects malformed or mixed callback and receiver targets", async () => {
  const validMedia = { type: "photo", fileId: "telegram-photo-file" };
  const telegramMethod = async () => true;
  await assert.rejects(
    sendNativeEphemeralMedia(environment(), {
      callbackQueryId: "valid-callback",
      chatId: CHAT_ID,
      receiverUserId: OWNER_ID,
    }, validMedia, { telegramMethod }),
    /ephemeral_delivery_target_ambiguous/,
  );
  await assert.rejects(
    sendNativeEphemeralMedia(environment(), {
      callbackQueryId: "contains whitespace",
    }, validMedia, { telegramMethod }),
    /ephemeral_delivery_target_ambiguous/,
  );
  await assert.rejects(
    sendNativeEphemeralMedia(environment(), {
      chatId: CHAT_ID,
    }, validMedia, { telegramMethod }),
    /ephemeral_delivery_target_ambiguous/,
  );
  await assert.rejects(
    sendNativeEphemeralMedia(environment(), {
      chatId: CHAT_ID,
      receiverUserId: 0,
    }, validMedia, { telegramMethod }),
    /ephemeral_delivery_target_ambiguous/,
  );
});


test("ephemeral media edits validate InputMedia fields by exact media type", async () => {
  const calls = [];
  const target = { chatId: 12345, receiverUserId: 12345, ephemeralMessageId: 120 };
  const telegramMethod = async (_env, method, params) => {
    calls.push({ method, params });
    return true;
  };

  await editNativeEphemeralMessageMedia(environment(), target, {
    type: "video",
    media: "telegram-video-id",
    caption: "ویدیو",
    width: 1280,
    height: 720,
    duration: 35,
    supports_streaming: true,
    has_spoiler: true,
    cover: "telegram-cover-id",
    start_timestamp: 3,
  }, {}, { telegramMethod });

  await editNativeEphemeralMessageMedia(environment(), target, {
    type: "audio",
    media: "telegram-audio-id",
    caption: "صوت",
    duration: 45,
    title: "عنوان",
    performer: "EL_AI",
  }, {}, { telegramMethod });

  assert.equal(calls[0].method, "editEphemeralMessageMedia");
  assert.equal(calls[0].params.media.supports_streaming, true);
  assert.equal(calls[0].params.media.cover, "telegram-cover-id");
  assert.equal(calls[0].params.media.start_timestamp, 3);
  assert.equal(calls[1].params.media.title, "عنوان");
  assert.equal(calls[1].params.media.performer, "EL_AI");

  await assert.rejects(
    editNativeEphemeralMessageMedia(environment(), target, {
      type: "audio",
      media: "telegram-audio-id",
      supports_streaming: true,
    }, {}, { telegramMethod }),
    /ephemeral_media_option_invalid/,
  );
  await assert.rejects(
    editNativeEphemeralMessageMedia(environment(), target, {
      type: "photo",
      media: "telegram-photo-id",
      duration: 10,
    }, {}, { telegramMethod }),
    /ephemeral_media_duration_invalid/,
  );
  await assert.rejects(
    editNativeEphemeralMessageMedia(environment(), target, {
      type: "document",
      media: "telegram-document-id",
      has_spoiler: true,
    }, {}, { telegramMethod }),
    /ephemeral_media_option_invalid/,
  );
});

test("ephemeral video notes cannot exceed Telegram's one-minute duration", async () => {
  const calls = [];
  const target = { callbackQueryId: "video-note-callback" };
  await sendNativeEphemeralMedia(environment(), target, {
    type: "video_note",
    fileId: "telegram-video-note-id",
    duration: 60,
    length: 240,
  }, {
    telegramMethod: async (_env, method, params) => {
      calls.push({ method, params });
      return true;
    },
  });
  assert.equal(calls[0].method, "sendVideoNote");
  assert.equal(calls[0].params.duration, 60);

  await assert.rejects(
    sendNativeEphemeralMedia(environment(), target, {
      type: "video_note",
      fileId: "telegram-video-note-id",
      duration: 61,
    }, { telegramMethod: async () => true }),
    /ephemeral_media_duration_invalid/,
  );
});


test("owner /botinvite returns Telegram's official ten-person invite link without inviting anyone", async () => {
  const calls = [];
  const sent = [];
  const result = await handleNativeTelegramUpdate(environment(), update("/botinvite"), {
    telegramMethod: async (_env, method, params) => {
      calls.push({ method, params });
      assert.equal(method, "getMe");
      return { id: OWNER_ID, username: "MR_SIAVASH_EL_AI" };
    },
    sendMessage: async (_env, _chatId, text) => sent.push(text),
  });

  assert.equal(result.status, "bot_invite_link_shown");
  assert.equal(result.url, "https://t.me/botinvite/MR_SIAVASH_EL_AI");
  assert.deepEqual(calls.map(call => call.method), ["getMe"]);
  assert.match(sent[0], /حداکثر ۱۰ نفر/);
  assert.match(sent[0], /کسی را خودکار اضافه نمی‌کند/);
});

test("non-owner cannot retrieve the owner bot invite link", async () => {
  const calls = [];
  const sent = [];
  const result = await handleNativeTelegramUpdate(environment(), {
    update_id: 9401,
    message: {
      text: "/botinvite",
      from: { id: 987654321 },
      chat: { id: 987654321, type: "private" },
    },
  }, {
    telegramMethod: async (_env, method) => { calls.push(method); return { username: "MR_SIAVASH_EL_AI" }; },
    sendMessage: async (_env, _chatId, text) => sent.push(text),
  });

  assert.equal(result.status, "owner_only");
  assert.deepEqual(calls, []);
  assert.equal(sent.length, 1);
});

test("bot invite link rejects an absent or malformed Bot API username", async () => {
  const sent = [];
  const result = await handleNativeTelegramUpdate(environment(), update("/botinvite"), {
    telegramMethod: async () => ({ id: OWNER_ID, username: "invalid username" }),
    sendMessage: async (_env, _chatId, text) => sent.push(text),
  });

  assert.equal(result.status, "bot_username_unavailable");
  assert.match(sent[0], /نام کاربری اصلی ربات/);
  assert.doesNotMatch(sent[0], /https:\/\/t\.me\/botinvite/);
});


test("WriteAccessAllowed.inviter is authorized only for the configured owner in the invited user's private chat", () => {
  const valid = {
    update_id: 9501,
    message: {
      from: { id: 987654321, first_name: "Invited User" },
      chat: { id: 987654321, type: "private" },
      write_access_allowed: {
        inviter: { id: OWNER_ID, first_name: "Owner" },
      },
    },
  };
  assert.deepEqual(authorizeNativeOwnerInviteAccess(valid, String(OWNER_ID)), {
    updateId: 9501,
    invitedUserId: 987654321,
    chatId: 987654321,
    inviterUserId: OWNER_ID,
  });
  assert.equal(authorizeNativeOwnerInviteAccess(valid, "987654321"), null);
  assert.equal(authorizeNativeOwnerInviteAccess({
    ...valid,
    message: { ...valid.message, chat: { id: -1001, type: "supergroup" } },
  }, String(OWNER_ID)), null);
  assert.equal(authorizeNativeOwnerInviteAccess({
    ...valid,
    message: { ...valid.message, write_access_allowed: { inviter: { id: OWNER_ID + 1 } } },
  }, String(OWNER_ID)), null);
  assert.equal(authorizeNativeOwnerInviteAccess({
    ...valid,
    message: { ...valid.message, from: { id: OWNER_ID, is_bot: true }, chat: { id: OWNER_ID, type: "private" } },
  }, String(OWNER_ID)), null);
});

test("owner invite service events are stored once and visible only in the owner's audit report", async () => {
  class InviteAuditD1 {
    constructor() { this.rows = new Map(); this.reads = 0; }
    prepare(sql) {
      const db = this;
      return {
        values: [],
        bind(...values) { this.values = values; return this; },
        async run() {
          if (!sql.includes("INSERT OR IGNORE INTO native_bot_invite_audit")) {
            throw new Error("unexpected invite audit write");
          }
          const [updateId, invitedUserId, chatId, inviterUserId, createdAt] = this.values;
          if (db.rows.has(updateId)) return { meta: { changes: 0 } };
          db.rows.set(updateId, { invited_user_id: invitedUserId, chat_id: chatId, inviter_user_id: inviterUserId, created_at: createdAt });
          return { meta: { changes: 1 } };
        },
        async first() {
          db.reads += 1;
          if (!sql.includes("SELECT COUNT(*) AS total FROM native_bot_invite_audit")) {
            throw new Error("unexpected invite audit first query");
          }
          const [inviterId] = this.values;
          return { total: [...db.rows.values()].filter(row => row.inviter_user_id === inviterId).length };
        },
        async all() {
          db.reads += 1;
          if (!sql.includes("SELECT invited_user_id, created_at FROM native_bot_invite_audit")) {
            throw new Error("unexpected invite audit list query");
          }
          const [inviterId] = this.values;
          return {
            results: [...db.rows.values()]
              .filter(row => row.inviter_user_id === inviterId)
              .sort((left, right) => right.created_at - left.created_at)
              .slice(0, 10)
              .map(({ invited_user_id, created_at }) => ({ invited_user_id, created_at })),
          };
        },
      };
    }
  }

  const db = new InviteAuditD1();
  const env = environment(db);
  const event = {
    update_id: 9510,
    message: {
      from: { id: 987654321 },
      chat: { id: 987654321, type: "private" },
      write_access_allowed: { inviter: { id: OWNER_ID } },
    },
  };
  const now = 1_800_000_000_000;
  const first = await handleNativeTelegramUpdate(env, event, { now: () => now });
  const duplicate = await handleNativeTelegramUpdate(env, event, { now: () => now + 1000 });
  assert.equal(first.status, "owner_invite_audited");
  assert.equal(duplicate.status, "owner_invite_duplicate");
  assert.equal(db.rows.size, 1);
  assert.equal(db.rows.get(9510).created_at, Math.floor(now / 1000));

  const sent = [];
  const report = await handleNativeTelegramUpdate(env, update("/inviteaudit", 9511), {
    sendMessage: async (_env, _chatId, text) => sent.push(text),
  });
  assert.equal(report.status, "invite_audit_reported");
  assert.equal(report.total, 1);
  assert.match(sent[0], /تعداد رویدادهای ثبت‌شده: 1/);
  assert.match(sent[0], /987654321/);
  assert.doesNotMatch(sent[0], /Invited User/);

  const beforePublicRead = db.reads;
  const publicSent = [];
  const publicReport = await handleNativeTelegramUpdate(environment(db), {
    update_id: 9512,
    message: {
      text: "/inviteaudit",
      from: { id: 987654321 },
      chat: { id: 987654321, type: "private" },
    },
  }, {
    sendMessage: async (_env, _chatId, text) => publicSent.push(text),
  });
  assert.equal(publicReport.status, "owner_only");
  assert.equal(db.reads, beforePublicRead);
  assert.equal(publicSent.length, 1);

  const foreignInviter = await handleNativeTelegramUpdate(env, {
    update_id: 9513,
    message: {
      from: { id: 987654322 },
      chat: { id: 987654322, type: "private" },
      write_access_allowed: { inviter: { id: OWNER_ID + 1 } },
    },
  }, { now: () => now });
  assert.equal(foreignInviter.status, "owner_invite_event_rejected");
  assert.equal(db.rows.size, 1);
});

test("owner invite events fail closed when native storage is unavailable", async () => {
  const env = environment();
  delete env.NATIVE_DB;
  await assert.rejects(
    () => handleNativeTelegramUpdate(env, {
      update_id: 9520,
      message: {
        from: { id: 987654321 },
        chat: { id: 987654321, type: "private" },
        write_access_allowed: { inviter: { id: OWNER_ID } },
      },
    }),
    /owner_invite_audit_storage_unavailable/,
  );
});


const GROUP_INTEL_CHAT_ID = -1001234567890;
const GROUP_INTEL_KEY = Buffer.alloc(32, 7).toString("base64url");

class GroupIntelD1 {
  constructor() {
    this.settings = new Map();
    this.consents = new Map();
    this.edges = new Map();
  }

  prepare(sql) {
    const db = this;
    let values = [];
    return {
      bind(...args) { values = args; return this; },
      async first() {
        if (sql.startsWith("SELECT enabled, retention_days FROM native_group_intel_settings")) {
          const row = db.settings.get(values[0]);
          return row ? { ...row } : null;
        }
        if (sql.startsWith("SELECT consent FROM native_group_intel_consents")) {
          const row = db.consents.get(values[0] + ":" + values[1]);
          return row ? { consent: row.consent } : null;
        }
        if (sql.startsWith("SELECT COUNT(*) AS participant_count FROM native_group_intel_consents")) {
          return { participant_count: [...db.consents.values()].filter(row => row.chat_id === values[0] && row.consent === 1).length };
        }
        throw new Error("unexpected GroupIntelD1 first query: " + sql);
      },
      async all() {
        if (sql.startsWith("SELECT e.source_key, e.target_key, e.interaction_count FROM native_group_intel_edges")) {
          const [chatId, cutoff] = values;
          const hasConsent = key => db.consents.get(chatId + ":" + key)?.consent === 1;
          return {
            results: [...db.edges.values()]
              .filter(edge => edge.chat_id === chatId && edge.last_seen >= cutoff &&
                hasConsent(edge.source_key) && hasConsent(edge.target_key))
              .sort((left, right) => right.interaction_count - left.interaction_count)
              .slice(0, 20)
              .map(edge => ({ ...edge })),
          };
        }
        throw new Error("unexpected GroupIntelD1 all query: " + sql);
      },
      async run() {
        if (sql.startsWith("INSERT INTO native_group_intel_settings")) {
          const [chatId, enabledAt, updatedAt] = values;
          db.settings.set(chatId, { chat_id: chatId, enabled: 1, retention_days: 14, enabled_at: enabledAt, updated_at: updatedAt });
          return { meta: { changes: 1 } };
        }
        if (sql.startsWith("INSERT INTO native_group_intel_consents")) {
          const [chatId, participantKey, _consent, updatedAt] = values;
          db.consents.set(chatId + ":" + participantKey, { chat_id: chatId, participant_key: participantKey, consent: 1, updated_at: updatedAt });
          return { meta: { changes: 1 } };
        }
        if (sql.startsWith("INSERT INTO native_group_intel_edges")) {
          const [chatId, sourceKey, targetKey, firstSeen, lastSeen] = values;
          const key = chatId + ":" + sourceKey + ":" + targetKey;
          const current = db.edges.get(key);
          db.edges.set(key, current
            ? { ...current, interaction_count: current.interaction_count + 1, last_seen: lastSeen }
            : { chat_id: chatId, source_key: sourceKey, target_key: targetKey, interaction_count: 1, first_seen: firstSeen, last_seen: lastSeen });
          return { meta: { changes: 1 } };
        }
        if (sql.startsWith("DELETE FROM native_group_intel_settings")) {
          db.settings.delete(values[0]);
          return { meta: { changes: 1 } };
        }
        if (sql.startsWith("DELETE FROM native_group_intel_edges WHERE chat_id = ? AND (source_key = ? OR target_key = ?)")) {
          const [chatId, participantKey] = values;
          let changes = 0;
          for (const [key, edge] of db.edges) {
            if (edge.chat_id === chatId && (edge.source_key === participantKey || edge.target_key === participantKey)) {
              db.edges.delete(key);
              changes += 1;
            }
          }
          return { meta: { changes } };
        }
        if (sql.startsWith("DELETE FROM native_group_intel_edges WHERE chat_id = ?")) {
          const [chatId] = values;
          let changes = 0;
          for (const [key, edge] of db.edges) {
            if (edge.chat_id === chatId) { db.edges.delete(key); changes += 1; }
          }
          return { meta: { changes } };
        }
        if (sql.startsWith("DELETE FROM native_group_intel_consents WHERE chat_id = ? AND participant_key = ?")) {
          db.consents.delete(values[0] + ":" + values[1]);
          return { meta: { changes: 1 } };
        }
        if (sql.startsWith("DELETE FROM native_group_intel_consents WHERE chat_id = ?")) {
          const [chatId] = values;
          let changes = 0;
          for (const [key, consent] of db.consents) {
            if (consent.chat_id === chatId) { db.consents.delete(key); changes += 1; }
          }
          return { meta: { changes } };
        }
        throw new Error("unexpected GroupIntelD1 run query: " + sql);
      },
    };
  }
}

function groupIntelEnvironment(db = new GroupIntelD1()) {
  return {
    ALLOWED_TELEGRAM_USER_ID: String(OWNER_ID),
    QUEUE_ENCRYPTION_KEY: GROUP_INTEL_KEY,
    NATIVE_DB: db,
  };
}

function groupIntelUpdate(text, userId, replyToUserId = null, updateId = 7001, chatId = GROUP_INTEL_CHAT_ID) {
  return {
    update_id: updateId,
    message: {
      text,
      from: { id: userId },
      chat: { id: chatId, type: "supergroup" },
      ...(replyToUserId ? { reply_to_message: { from: { id: replyToUserId } } } : {}),
    },
  };
}

const groupIntelAdminDeps = {
  telegramMethod: async (_env, method) => {
    if (method === "getMe") return { id: 777 };
    if (method === "getChatMember") return { status: "administrator" };
    throw new Error("unexpected group admin method " + method);
  },
};

test("group intel requires both the bot and requester to be administrators to enable", async () => {
  const db = new GroupIntelD1();
  const sent = [];
  const result = await handleNativeTelegramUpdate(groupIntelEnvironment(db), groupIntelUpdate("/intel enable", OWNER_ID), {
    ...groupIntelAdminDeps,
    sendMessage: async (_env, _chatId, text) => sent.push(text),
    now: () => 1_800_000_000_000,
  });
  assert.equal(result.status, "group_intel_enabled");
  assert.equal(db.settings.get(GROUP_INTEL_CHAT_ID).retention_days, 14);
  assert.match(sent[0], /رضایت جداگانه هر دو عضو/);
});

test("group intel consent stores a group-scoped HMAC pseudonym and opt-out deletes incident edges", async () => {
  const db = new GroupIntelD1();
  db.settings.set(GROUP_INTEL_CHAT_ID, { chat_id: GROUP_INTEL_CHAT_ID, enabled: 1, retention_days: 14 });
  const env = groupIntelEnvironment(db);
  const optedIn = await handleNativeTelegramUpdate(env, groupIntelUpdate("/intel consent on", 111), {
    sendMessage: async () => {}, now: () => 1_800_000_000_000,
  });
  assert.equal(optedIn.status, "group_intel_consent_enabled");
  const key = [...db.consents.values()][0].participant_key;
  assert.match(key, /^[a-f0-9]{64}$/);
  assert.equal(key.includes("111"), false);
  db.edges.set("test-edge", {
    chat_id: GROUP_INTEL_CHAT_ID, source_key: key, target_key: "b".repeat(64),
    interaction_count: 2, first_seen: 1, last_seen: 1,
  });
  const optedOut = await handleNativeTelegramUpdate(env, groupIntelUpdate("/intel consent off", 111, null, 7002), {
    sendMessage: async () => {}, now: () => 1_800_000_001_000,
  });
  assert.equal(optedOut.status, "group_intel_consent_disabled");
  assert.equal(db.consents.size, 0);
  assert.equal(db.edges.size, 0);
});

test("group intel pseudonyms are stable within a group but separated across groups", async () => {
  const db = new GroupIntelD1();
  const secondChatId = -1009876543210;
  db.settings.set(GROUP_INTEL_CHAT_ID, { chat_id: GROUP_INTEL_CHAT_ID, enabled: 1, retention_days: 14 });
  db.settings.set(secondChatId, { chat_id: secondChatId, enabled: 1, retention_days: 14 });
  const env = groupIntelEnvironment(db);

  await handleNativeTelegramUpdate(env, groupIntelUpdate("/intel consent on", 111, null, 7600), { sendMessage: async () => {} });
  const firstKey = [...db.consents.values()].find(row => row.chat_id === GROUP_INTEL_CHAT_ID).participant_key;

  await handleNativeTelegramUpdate(env, groupIntelUpdate("/intel consent on", 111, null, 7601), { sendMessage: async () => {} });
  const repeatedKey = [...db.consents.values()].find(row => row.chat_id === GROUP_INTEL_CHAT_ID).participant_key;

  await handleNativeTelegramUpdate(env, groupIntelUpdate("/intel consent on", 111, null, 7602, secondChatId), { sendMessage: async () => {} });
  const secondGroupKey = [...db.consents.values()].find(row => row.chat_id === secondChatId).participant_key;

  assert.match(firstKey, /^[a-f0-9]{64}$/);
  assert.equal(repeatedKey, firstKey);
  assert.notEqual(secondGroupKey, firstKey);
  assert.equal(firstKey.includes("111"), false);
  assert.equal(secondGroupKey.includes("111"), false);
});

test("group replies are counted only when both participants opted in and message text is discarded", async () => {
  const db = new GroupIntelD1();
  db.settings.set(GROUP_INTEL_CHAT_ID, { chat_id: GROUP_INTEL_CHAT_ID, enabled: 1, retention_days: 14 });
  const env = groupIntelEnvironment(db);
  const userIds = [101, 202];
  for (const [index, userId] of userIds.entries()) {
    const consent = await handleNativeTelegramUpdate(env, groupIntelUpdate("/intel consent on", userId, null, 7100 + index), {
      sendMessage: async () => {}, now: () => 1_800_000_000_000,
    });
    assert.equal(consent.status, "group_intel_consent_enabled");
  }
  const result = await handleNativeTelegramUpdate(env, groupIntelUpdate("این متن نباید ذخیره شود", userIds[0], userIds[1], 7200), {
    now: () => 1_800_000_002_000,
  });
  assert.equal(result.status, "group_intel_interaction_recorded");
  assert.equal(db.edges.size, 1);
  const stored = JSON.stringify([...db.edges.values()][0]);
  assert.equal(stored.includes("این متن نباید ذخیره شود"), false);
  assert.equal(stored.includes(String(userIds[0])), false);
  assert.equal(stored.includes(String(userIds[1])), false);
});

test("group intel ignores media-only and caption-only replies", async () => {
  const db = new GroupIntelD1();
  db.settings.set(GROUP_INTEL_CHAT_ID, { chat_id: GROUP_INTEL_CHAT_ID, enabled: 1, retention_days: 14 });
  const env = groupIntelEnvironment(db);
  for (const userId of [101, 202]) {
    await handleNativeTelegramUpdate(env, groupIntelUpdate("/intel consent on", userId), {
      sendMessage: async () => {},
    });
  }

  const mediaOnly = {
    update_id: 7250,
    message: {
      from: { id: 101 },
      chat: { id: GROUP_INTEL_CHAT_ID, type: "supergroup" },
      photo: [{ file_id: "media-file-id", file_unique_id: "media-unique-id" }],
      reply_to_message: { from: { id: 202 } },
    },
  };
  const captionOnly = {
    update_id: 7251,
    message: {
      from: { id: 101 },
      chat: { id: GROUP_INTEL_CHAT_ID, type: "supergroup" },
      caption: "caption must not be interpreted as a text message",
      photo: [{ file_id: "caption-file-id", file_unique_id: "caption-unique-id" }],
      reply_to_message: { from: { id: 202 } },
    },
  };

  const mediaResult = await handleNativeTelegramUpdate(env, mediaOnly, {});
  const captionResult = await handleNativeTelegramUpdate(env, captionOnly, {});
  assert.equal(mediaResult.status, "ignored");
  assert.equal(captionResult.status, "ignored");
  assert.equal(db.edges.size, 0);
});

test("group intel ignores replies when either participant has not consented", async () => {
  const db = new GroupIntelD1();
  db.settings.set(GROUP_INTEL_CHAT_ID, { chat_id: GROUP_INTEL_CHAT_ID, enabled: 1, retention_days: 14 });
  const env = groupIntelEnvironment(db);
  await handleNativeTelegramUpdate(env, groupIntelUpdate("/intel consent on", 101), { sendMessage: async () => {} });
  const result = await handleNativeTelegramUpdate(env, groupIntelUpdate("not stored", 101, 202), {});
  assert.equal(result.status, "group_intel_consent_missing");
  assert.equal(db.edges.size, 0);
});

test("group interaction graph requires five consenting participants and uses per-report aliases", async () => {
  const db = new GroupIntelD1();
  db.settings.set(GROUP_INTEL_CHAT_ID, { chat_id: GROUP_INTEL_CHAT_ID, enabled: 1, retention_days: 14 });
  const env = groupIntelEnvironment(db);
  const users = [101, 202, 303, 404, 505];
  for (const [index, userId] of users.entries()) {
    await handleNativeTelegramUpdate(env, groupIntelUpdate("/intel consent on", userId, null, 7300 + index), {
      sendMessage: async () => {}, now: () => 1_800_000_000_000,
    });
  }
  for (let index = 0; index < users.length; index++) {
    await handleNativeTelegramUpdate(env, groupIntelUpdate("reply", users[index], users[(index + 1) % users.length], 7400 + index), {
      now: () => 1_800_000_002_000,
    });
  }
  assert.equal(db.edges.size, 5, "each consented reply should produce one directed edge");
  assert.equal([...db.edges.values()].filter(edge => edge.last_seen >= 1_800_000_003 - 14 * 86400).length, 5);
  const sent = [];
  const documents = [];
  const result = await handleNativeTelegramUpdate(env, groupIntelUpdate("/intel graph", OWNER_ID, null, 7500), {
    ...groupIntelAdminDeps,
    sendMessage: async (_env, chatId, text) => sent.push({ chatId, text }),
    sendDocument: async (_env, chatId, svg, filename, caption, threadId) => {
      documents.push({ chatId, svg, filename, caption, threadId });
    },
    now: () => 1_800_000_003_000,
  });
  assert.equal(result.status, "group_intel_graph_shown");
  assert.equal(result.visual_delivered, true);
  assert.equal(result.private_delivery, true);
  assert.equal(documents.length, 1);
  assert.equal(documents[0].chatId, OWNER_ID);
  assert.equal(documents[0].threadId, 0);
  assert.equal(documents[0].filename, "el-ai-group-interactions.svg");
  assert.match(documents[0].svg, /<svg/);
  assert.match(documents[0].svg, /گره 01/);
  assert.doesNotMatch(documents[0].svg, />(?:101|202|303|404|505)</);
  assert.equal(sent.length, 1);
  assert.equal(sent[0].chatId, GROUP_INTEL_CHAT_ID);
  assert.match(sent[0].text, /گفت‌وگوی خصوصی/);
  assert.doesNotMatch(sent[0].text, /گره 01|اعضای رضایت‌داده|یال‌های نمایش|ریپلای‌های ثبت‌شده|101|202|303|404|505|@/);

  const fallbackMessages = [];
  const fallback = await handleNativeTelegramUpdate(env, groupIntelUpdate("/intel graph", OWNER_ID, null, 7501), {
    ...groupIntelAdminDeps,
    sendDocument: async () => { throw new Error("document delivery unavailable"); },
    sendMessage: async (_env, chatId, text) => fallbackMessages.push({ chatId, text }),
    now: () => 1_800_000_004_000,
  });
  assert.equal(fallback.status, "group_intel_graph_shown");
  assert.equal(fallback.visual_delivered, false);
  assert.equal(fallback.private_delivery, true);
  assert.equal(fallbackMessages.length, 2);
  assert.equal(fallbackMessages[0].chatId, OWNER_ID);
  assert.match(fallbackMessages[0].text, /نمای متنی/);
  assert.match(fallbackMessages[0].text, /گره 01/);
  assert.equal(fallbackMessages[1].chatId, GROUP_INTEL_CHAT_ID);
  assert.match(fallbackMessages[1].text, /گفت‌وگوی خصوصی/);
  assert.doesNotMatch(fallbackMessages[1].text, /گره 01|اعضای رضایت‌داده|یال‌های نمایش|ریپلای‌های ثبت‌شده|101|202|303|404|505|@/);

  const failedPrivateMessages = [];
  const privateUnavailable = await handleNativeTelegramUpdate(env, groupIntelUpdate("/intel graph", OWNER_ID, null, 7503), {
    ...groupIntelAdminDeps,
    sendDocument: async () => { throw new Error("private document delivery unavailable"); },
    sendMessage: async (_env, chatId, text) => {
      if (chatId === OWNER_ID) throw new Error("private chat not started");
      failedPrivateMessages.push({ chatId, text });
    },
    now: () => 1_800_000_004_500,
  });
  assert.equal(privateUnavailable.status, "group_intel_private_delivery_required");
  assert.equal(privateUnavailable.private_delivery, false);
  assert.equal(failedPrivateMessages.length, 1);
  assert.equal(failedPrivateMessages[0].chatId, GROUP_INTEL_CHAT_ID);
  assert.match(failedPrivateMessages[0].text, /گفت‌وگوی خصوصی/);
  assert.doesNotMatch(failedPrivateMessages[0].text, /گره 01|اعضای رضایت‌داده|یال‌های نمایش|ریپلای‌های ثبت‌شده|101|202|303|404|505|@/);

  let uploadUrl = "";
  let uploadInit = null;
  let uploadedSvg = "";
  const multipart = await handleNativeTelegramUpdate(
    { ...env, TELEGRAM_BOT_TOKEN: "123456789:TEST_TOKEN" },
    groupIntelUpdate("/intel graph", OWNER_ID, null, 7502),
    {
      ...groupIntelAdminDeps,
      sendMessage: async () => {},
      fetch: async (url, init) => {
        uploadUrl = url;
        uploadInit = init;
        assert.ok(init.body instanceof FormData);
        assert.equal(init.body.get("chat_id"), String(OWNER_ID));
        assert.equal(init.body.get("message_thread_id"), null);
        assert.equal(init.body.get("document").name, "el-ai-group-interactions.svg");
        assert.equal(init.body.get("document").type, "image/svg+xml");
        uploadedSvg = await init.body.get("document").text();
        return { status: 200, ok: true, json: async () => ({ ok: true, result: { message_id: 999 } }) };
      },
      now: () => 1_800_000_005_000,
    },
  );
  assert.equal(multipart.visual_delivered, true);
  assert.match(uploadUrl, /api\.telegram\.org\/bot123456789:TEST_TOKEN\/sendDocument$/);
  assert.equal(uploadInit.method, "POST");
  assert.equal(uploadInit.redirect, "manual");
  assert.match(uploadedSvg, /<svg/);
});

test("group graph is denied below the minimum consent cohort", async () => {
  const db = new GroupIntelD1();
  db.settings.set(GROUP_INTEL_CHAT_ID, { chat_id: GROUP_INTEL_CHAT_ID, enabled: 1, retention_days: 14 });
  const sent = [];
  const result = await handleNativeTelegramUpdate(groupIntelEnvironment(db), groupIntelUpdate("/intel graph", OWNER_ID), {
    ...groupIntelAdminDeps,
    sendMessage: async (_env, _chatId, text) => sent.push(text),
  });
  assert.equal(result.status, "group_intel_minimum_cohort");
  assert.match(sent[0], /حداقل ۵ عضو/);
});

test("group analytics cannot be enabled by a non-admin", async () => {
  const db = new GroupIntelD1();
  const sent = [];
  const result = await handleNativeTelegramUpdate(groupIntelEnvironment(db), groupIntelUpdate("/intel enable", OWNER_ID), {
    telegramMethod: async (_env, method) => method === "getMe" ? { id: 777 } : { status: "member" },
    sendMessage: async (_env, _chatId, text) => sent.push(text),
  });
  assert.equal(result.status, "group_intel_admin_required");
  assert.equal(db.settings.size, 0);
  assert.match(sent[0], /هم درخواست‌دهنده و هم ربات/);
});

test("disabling group analytics removes that group's settings, consents and edges", async () => {
  const db = new GroupIntelD1();
  db.settings.set(GROUP_INTEL_CHAT_ID, { chat_id: GROUP_INTEL_CHAT_ID, enabled: 1, retention_days: 14 });
  db.consents.set(GROUP_INTEL_CHAT_ID + ":a", { chat_id: GROUP_INTEL_CHAT_ID, participant_key: "a", consent: 1 });
  db.edges.set(GROUP_INTEL_CHAT_ID + ":a:b", {
    chat_id: GROUP_INTEL_CHAT_ID, source_key: "a", target_key: "b", interaction_count: 1, first_seen: 1, last_seen: 1,
  });
  const result = await handleNativeTelegramUpdate(groupIntelEnvironment(db), groupIntelUpdate("/intel disable", OWNER_ID), {
    ...groupIntelAdminDeps,
    sendMessage: async () => {},
  });
  assert.equal(result.status, "group_intel_disabled");
  assert.equal(db.settings.size, 0);
  assert.equal(db.consents.size, 0);
  assert.equal(db.edges.size, 0);
});



test("sticker command can look up public sticker set metadata by pack name", async () => {
  const calls = [];
  const richMessages = [];
  const result = await handleNativeTelegramUpdate(environment(), update("/sticker TestPack_by_bot"), {
    telegramMethod: async (_env, method, params) => {
      calls.push({ method, params });
      assert.equal(method, "getStickerSet");
      return {
        title: "Test Sticker Pack",
        stickers: [{ emoji: "✨", width: 512, height: 512, is_animated: true }],
      };
    },
    sendRichMessage: async (_env, payload) => richMessages.push(payload),
  });
  assert.equal(result.status, "sticker_set_info_shown");
  assert.equal(result.stickers, 1);
  assert.deepEqual(calls, [{ method: "getStickerSet", params: { name: "TestPack_by_bot" } }]);
  assert.match(richMessages[0].rich_message.html, /Test Sticker Pack/);
  assert.match(richMessages[0].rich_message.html, /تعداد استیکرهای بسته: 1/);
  assert.match(richMessages[0].rich_message.html, /TestPack_by_bot/);
  assert.doesNotMatch(richMessages[0].rich_message.html, /creator|phone|user_id/i);
});

test("sticker set lookup validates the pack name before making a Telegram API call", async () => {
  let apiCalls = 0;
  const sent = [];
  const result = await handleNativeTelegramUpdate(environment(), update("/sticker https://t.me/addstickers/TestPack"), {
    telegramMethod: async () => { apiCalls += 1; throw new Error("must not be called"); },
    sendMessage: async (_env, _chatId, text) => sent.push(text),
  });
  assert.equal(result.status, "invalid_sticker_set_name");
  assert.equal(apiCalls, 0);
  assert.match(sent[0], /نام بسته معتبر نیست/);
});



class NativeUsageAnalyticsD1 extends MemoryD1 {
  constructor() {
    super();
    this.usage = new Map();
    this.usageWriteParams = [];
    this.failUsageStorage = false;
  }

  prepare(sql) {
    if (!sql.includes("native_usage_daily_aggregates")) return super.prepare(sql);
    const db = this;
    let values = [];
    return {
      bind(...args) { values = args; return this; },
      async run() {
        if (db.failUsageStorage) throw new Error("usage_schema_missing");
        if (sql.startsWith("INSERT INTO native_usage_daily_aggregates")) {
          const [dayUtc, category, updatedAt] = values;
          db.usageWriteParams.push([...values]);
          const key = dayUtc + ":" + category;
          const previous = db.usage.get(key);
          db.usage.set(key, {
            day_utc: dayUtc,
            category,
            event_count: Math.min(1_000_000, (previous?.event_count || 0) + 1),
            updated_at: updatedAt,
          });
          return { meta: { changes: 1 } };
        }
        if (sql.startsWith("DELETE FROM native_usage_daily_aggregates")) {
          const [cutoff] = values;
          let changes = 0;
          for (const [key, row] of db.usage) {
            if (row.day_utc < cutoff) {
              db.usage.delete(key);
              changes += 1;
            }
          }
          return { meta: { changes } };
        }
        throw new Error("unexpected_usage_write");
      },
      async all() {
        if (db.failUsageStorage) throw new Error("usage_schema_missing");
        if (sql.includes("GROUP BY category")) {
          const [fromDay, toDay] = values;
          const totals = new Map();
          for (const row of db.usage.values()) {
            if (row.day_utc < fromDay || row.day_utc > toDay) continue;
            totals.set(row.category, (totals.get(row.category) || 0) + row.event_count);
          }
          return { results: [...totals.entries()].map(([category, event_count]) => ({ category, event_count })) };
        }
        throw new Error("unexpected_usage_read");
      },
      async first() {
        if (db.failUsageStorage) throw new Error("usage_schema_missing");
        if (sql.includes("COUNT(DISTINCT day_utc)")) {
          const [fromDay, toDay] = values;
          const rows = [...db.usage.values()].filter(row => row.day_utc >= fromDay && row.day_utc <= toDay);
          return {
            total_events: rows.reduce((sum, row) => sum + row.event_count, 0),
            active_days: new Set(rows.map(row => row.day_utc)).size,
          };
        }
        throw new Error("unexpected_usage_first");
      },
    };
  }
}

test("native owner usage analytics stores only UTC day, allowlisted category and aggregate count", async () => {
  const db = new NativeUsageAnalyticsD1();
  const sent = [];
  const nowMs = Date.UTC(2026, 11, 5, 12, 0, 0);
  const result = await handleNativeTelegramUpdate(environment(db), update("/help"), {
    now: () => nowMs,
    sendMessage: async (_env, chatId, text) => sent.push({ chatId, text }),
  });

  assert.equal(result.status, "replied");
  assert.equal(db.usage.size, 1);
  assert.deepEqual(db.usageWriteParams, [["2026-12-05", "telegram", Math.floor(nowMs / 1000), 1_000_000]]);
  const stored = [...db.usage.values()][0];
  assert.deepEqual(Object.keys(stored).sort(), ["category", "day_utc", "event_count", "updated_at"]);
  assert.equal(stored.event_count, 1);
  assert.doesNotMatch(JSON.stringify(stored), new RegExp(String(OWNER_ID)));
  assert.equal(sent[0].chatId, CHAT_ID);
});

test("native usage analytics ignores public users and never stores their identifiers", async () => {
  const db = new NativeUsageAnalyticsD1();
  const sent = [];
  const publicId = 99887766;
  const result = await handleNativeTelegramUpdate(environment(db), update("/help", {
    from: { id: publicId },
    chat: { id: publicId, type: "private" },
  }), {
    now: () => Date.UTC(2026, 11, 5, 12, 0, 0),
    sendMessage: async (_env, chatId, text) => sent.push({ chatId, text }),
  });

  assert.equal(result.status, "replied");
  assert.equal(db.usage.size, 0);
  assert.equal(db.usageWriteParams.length, 0);
  assert.equal(sent[0].chatId, publicId);
});

test("native /analytics is owner-only and returns bounded aggregate totals", async () => {
  const db = new NativeUsageAnalyticsD1();
  db.usage.set("2026-12-04:productivity", {
    day_utc: "2026-12-04", category: "productivity", event_count: 2, updated_at: 1_796_436_000,
  });
  db.usage.set("2026-12-05:telegram", {
    day_utc: "2026-12-05", category: "telegram", event_count: 3, updated_at: 1_796_522_400,
  });
  const sent = [];
  const nowMs = Date.UTC(2026, 11, 5, 12, 0, 0);
  const result = await handleNativeTelegramUpdate(environment(db), update("/analytics"), {
    now: () => nowMs,
    sendMessage: async (_env, chatId, text) => sent.push({ chatId, text }),
  });

  assert.equal(result.status, "usage_analytics_shown");
  assert.match(sent[0].text, /گزارش ۳۰ روز گذشته/);
  assert.match(sent[0].text, /مجموع فعالیت‌ها: 6/);
  assert.match(sent[0].text, /روزهای فعال: 2/);
  assert.match(sent[0].text, /productivity|بهره‌وری/);
  assert.match(sent[0].text, /telegram|تلگرام/);
  assert.doesNotMatch(sent[0].text, new RegExp(String(OWNER_ID)));
  assert.doesNotMatch(sent[0].text, /99887766|update_id|chat_id/i);
});

test("native /analytics rejects a non-owner without reading aggregate storage", async () => {
  const db = new NativeUsageAnalyticsD1();
  const sent = [];
  const publicId = 99887766;
  const result = await handleNativeTelegramUpdate(environment(db), update("/analytics", {
    from: { id: publicId },
    chat: { id: publicId, type: "private" },
  }), {
    now: () => Date.UTC(2026, 11, 5, 12, 0, 0),
    sendMessage: async (_env, chatId, text) => sent.push({ chatId, text }),
  });

  assert.equal(result.status, "owner_only");
  assert.equal(db.usage.size, 0);
  assert.equal(db.usageWriteParams.length, 0);
  assert.match(sent[0].text, /فقط برای مالک/);
});

test("native usage analytics storage failures do not block ordinary owner commands", async () => {
  const db = new NativeUsageAnalyticsD1();
  db.failUsageStorage = true;
  const sent = [];
  const result = await handleNativeTelegramUpdate(environment(db), update("/help"), {
    now: () => Date.UTC(2026, 11, 5, 12, 0, 0),
    sendMessage: async (_env, chatId, text) => sent.push({ chatId, text }),
  });

  assert.equal(result.status, "replied");
  assert.equal(sent.length, 1);
  assert.match(sent[0].text, /دستورهای عمومی/);
});

test("native /analytics fails closed when migration 0012 is not present", async () => {
  const db = new NativeUsageAnalyticsD1();
  db.failUsageStorage = true;
  const sent = [];
  const result = await handleNativeTelegramUpdate(environment(db), update("/analytics"), {
    now: () => Date.UTC(2026, 11, 5, 12, 0, 0),
    sendMessage: async (_env, chatId, text) => sent.push({ chatId, text }),
  });

  assert.equal(result.status, "usage_analytics_unavailable");
  assert.match(sent[0].text, /مهاجرت پایگاه داده/);
});


test("native usage analytics excludes group updates", async () => {
  const db = new NativeUsageAnalyticsD1();
  const result = await handleNativeTelegramUpdate(environment(db), {
    update_id: 9901,
    message: {
      text: "پیام گروهی",
      from: { id: OWNER_ID },
      chat: { id: -1001234567890, type: "supergroup" },
    },
  }, {
    now: () => Date.UTC(2026, 11, 5, 12, 0, 0),
    sendMessage: async () => {},
  });

  assert.equal(result.status, "ignored");
  assert.equal(db.usage.size, 0);
  assert.equal(db.usageWriteParams.length, 0);
});

test("native readiness requires the daily usage aggregate schema", async () => {
  const probes = [];
  const env = {
    NATIVE_DB: {
      prepare(sql) {
        return {
          async all() {
            probes.push(sql);
            return { results: [] };
          },
        };
      },
    },
  };

  assert.equal(await checkNativeSchema(env), true);
  assert.ok(probes.some(sql => sql.includes("FROM native_usage_daily_aggregates")));
});
