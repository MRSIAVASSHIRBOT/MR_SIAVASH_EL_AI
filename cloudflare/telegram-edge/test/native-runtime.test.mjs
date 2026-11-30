import assert from "node:assert/strict";
import test from "node:test";

import {
  authorizeNativeMessage,
  buildAiMessages,
  decryptConversationPayload,
  encryptConversationPayload,
  handleNativeTelegramUpdate,
  parseNativeCommand,
} from "../src/native.js";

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
    this.rate = null;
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
        if (sql.includes("FROM native_conversation_messages")) {
          return {
            results: [...db.messages]
              .sort((a, b) => b.created_at - a.created_at)
              .slice(0, 8)
              .map(({ role, payload_ciphertext }) => ({ role, payload_ciphertext })),
          };
        }
        throw new Error("unexpected query");
      },
      async first() {
        if (sql.includes("SELECT payload_ciphertext FROM native_conversation_messages")) {
          const [scope, updateId] = this.values;
          const row = db.messages.find((item) =>
            item.owner_scope === scope && item.update_id === updateId && item.role === "assistant"
          );
          return row ? { payload_ciphertext: row.payload_ciphertext } : null;
        }
        if (sql.includes("native_rate_limits")) {
          const [scope, windowStart] = this.values;
          if (!db.rate || db.rate.owner_scope !== scope || db.rate.window_start !== windowStart) {
            db.rate = { owner_scope: scope, window_start: windowStart, request_count: 1 };
          } else {
            db.rate.request_count += 1;
          }
          return { request_count: db.rate.request_count };
        }
        throw new Error("unexpected query");
      },
      async run() {
        if (sql.includes("INSERT INTO native_conversation_messages")) {
          const [message_id, owner_scope, update_id, payload_ciphertext, created_at] = this.values;
          const role = sql.includes("'user'") ? "user" : "assistant";
          if (!db.messages.some((item) => item.update_id === update_id && item.role === role)) {
            db.messages.push({ message_id, owner_scope, update_id, role, payload_ciphertext, created_at });
          }
          return { meta: { changes: 1 } };
        }
        if (sql.includes("DELETE FROM native_conversation_messages")) {
          const [scope] = this.values;
          const before = db.messages.length;
          db.messages = db.messages.filter((item) => item.owner_scope !== scope);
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

test("authorizes only the configured owner in a private chat", () => {
  assert.equal(authorizeNativeMessage(update("سلام"), String(OWNER_ID)).userId, OWNER_ID);
  assert.equal(
    authorizeNativeMessage(update("سلام", { from: { id: 987654321 } }), String(OWNER_ID)),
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

test("does not call AI or persist messages from a non-owner or group chat", async () => {
  const db = new MemoryD1();
  const env = environment(db);
  let calls = 0;
  const nonOwner = update("hello", { from: { id: 999 } });
  const group = update("hello", { chat: { id: -1001, type: "group" } });
  const deps = { runAI: async () => { calls += 1; }, sendMessage: async () => {} };
  assert.equal((await handleNativeTelegramUpdate(env, nonOwner, deps)).status, "ignored");
  assert.equal((await handleNativeTelegramUpdate(env, group, deps)).status, "ignored");
  assert.equal(calls, 0);
  assert.equal(db.messages.length, 0);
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
    result = await handleNativeTelegramUpdate(env, update("/start"));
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
      () => handleNativeTelegramUpdate(env, update("/start")),
      /telegram_redirect_rejected/,
    );
  } finally {
    globalThis.fetch = originalFetch;
  }

  assert.equal(calls.length, 1);
  assert.equal(calls[0].redirect, "manual");
  assert.ok(calls[0].url.includes("/bot123456:"));
});
