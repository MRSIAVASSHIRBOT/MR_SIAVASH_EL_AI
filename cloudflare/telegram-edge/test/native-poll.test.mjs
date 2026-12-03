import assert from "node:assert/strict";
import test from "node:test";

import {
  handleNativeTelegramUpdate,
  parseNativePollCommand,
} from "../src/native.js";

const OWNER_ID = 123456789;
const NOW = 1_800_000_000_000;

function update(text, updateId = 9001, userId = OWNER_ID) {
  return {
    update_id: updateId,
    message: {
      text,
      from: { id: userId },
      chat: { id: userId, type: "private" },
    },
  };
}

class PollD1 {
  constructor() {
    this.deliveries = new Map();
  }

  prepare(sql) {
    const db = this;
    let values = [];
    return {
      bind(...args) {
        values = args;
        return this;
      },
      async first() {
        if (sql.includes("FROM native_poll_deliveries WHERE update_id = ?")) {
          const row = db.deliveries.get(values[0]);
          return row ? { ...row } : null;
        }
        throw new Error("unexpected poll D1 first query: " + sql);
      },
      async run() {
        if (sql.startsWith("INSERT OR IGNORE INTO native_poll_deliveries")) {
          const [updateId, ownerScope, digest, createdAt, updatedAt] = values;
          if (db.deliveries.has(updateId)) return { meta: { changes: 0 } };
          db.deliveries.set(updateId, {
            update_id: updateId,
            owner_scope: ownerScope,
            payload_digest: digest,
            status: "pending",
            message_id: null,
            failure_reason: null,
            created_at: createdAt,
            updated_at: updatedAt,
          });
          return { meta: { changes: 1 } };
        }
        if (sql.startsWith("UPDATE native_poll_deliveries SET status = 'sending'")) {
          const [updatedAt, updateId, ownerScope, digest] = values;
          const row = db.deliveries.get(updateId);
          if (!row || row.owner_scope !== ownerScope || row.payload_digest !== digest || row.status !== "pending") {
            return { meta: { changes: 0 } };
          }
          row.status = "sending";
          row.updated_at = updatedAt;
          return { meta: { changes: 1 } };
        }
        if (sql.startsWith("UPDATE native_poll_deliveries SET status = 'sent'")) {
          const [messageId, updatedAt, updateId, ownerScope, digest] = values;
          const row = db.deliveries.get(updateId);
          if (!row || row.owner_scope !== ownerScope || row.payload_digest !== digest || row.status !== "sending") {
            return { meta: { changes: 0 } };
          }
          row.status = "sent";
          row.message_id = messageId;
          row.updated_at = updatedAt;
          return { meta: { changes: 1 } };
        }
        if (sql.startsWith("UPDATE native_poll_deliveries SET status = 'failed'")) {
          const [reason, updatedAt, updateId, ownerScope, digest] = values;
          const row = db.deliveries.get(updateId);
          if (!row || row.owner_scope !== ownerScope || row.payload_digest !== digest || row.status !== "sending") {
            return { meta: { changes: 0 } };
          }
          row.status = "failed";
          row.failure_reason = reason;
          row.updated_at = updatedAt;
          return { meta: { changes: 1 } };
        }
        throw new Error("unexpected poll D1 run query: " + sql);
      },
    };
  }
}

function environment(db = new PollD1()) {
  return {
    ALLOWED_TELEGRAM_USER_ID: String(OWNER_ID),
    TELEGRAM_BOT_TOKEN: "123456789:test-token",
    NATIVE_DB: db,
  };
}

test("parses regular poll and quiz commands with Telegram bot suffix", () => {
  assert.deepEqual(parseNativePollCommand("/poll@sample_bot Question? | A ; B"), {
    question: "Question?",
    options: ["A", "B"],
    type: "regular",
    correctOptionId: null,
  });
  assert.deepEqual(parseNativePollCommand("/quiz Question? | Correct ; Wrong"), {
    question: "Question?",
    options: ["Correct", "Wrong"],
    type: "quiz",
    correctOptionId: 0,
  });
});

test("validates Telegram UTF-16 limits and option counts", () => {
  assert.equal(parseNativePollCommand("/poll " + "😀".repeat(150) + " | A ; B").question.length, 300);
  assert.throws(() => parseNativePollCommand("/poll " + "😀".repeat(151) + " | A ; B"));
  assert.equal(parseNativePollCommand("/poll Q? | A").options.length, 1);
  assert.throws(() => parseNativePollCommand("/poll Q? | A ; ; B"));
  assert.throws(() => parseNativePollCommand("/poll Q? | " + "x".repeat(101) + " ; B"));
  assert.throws(() => parseNativePollCommand("/poll Q? | " + Array.from({ length: 13 }, (_, index) => "O" + index).join(" ; ")));
});

test("sends a native poll once and persists only its digest", async () => {
  const db = new PollD1();
  const env = environment(db);
  const calls = [];
  const deps = {
    now: () => NOW,
    sendPoll: async (_env, payload) => {
      calls.push(payload);
      return { message_id: 501 };
    },
  };

  const result = await handleNativeTelegramUpdate(env, update("/poll Best language? | Python ; Rust"), deps);
  assert.equal(result.status, "poll_created");
  assert.equal(calls.length, 1);
  assert.deepEqual(calls[0], {
    chat_id: OWNER_ID,
    question: "Best language?",
    options: [{ text: "Python" }, { text: "Rust" }],
    type: "regular",
    is_anonymous: true,
    allows_multiple_answers: false,
  });
  const row = db.deliveries.get(9001);
  assert.equal(row.status, "sent");
  assert.equal(row.message_id, 501);
  assert.match(row.payload_digest, /^[a-f0-9]{64}$/);
  assert.equal(JSON.stringify(row).includes("Best language?"), false);
  assert.equal(JSON.stringify(row).includes("Python"), false);

  const repeated = await handleNativeTelegramUpdate(env, update("/poll Best language? | Python ; Rust"), deps);
  assert.equal(repeated.status, "already_delivered");
  assert.equal(calls.length, 1);
});

test("sends a native quiz with the first option marked correct", async () => {
  const calls = [];
  const deps = {
    now: () => NOW,
    sendPoll: async (_env, payload) => {
      calls.push(payload);
      return { message_id: 502 };
    },
  };
  const result = await handleNativeTelegramUpdate(
    environment(),
    update("/quiz 2 + 2 = ? | 4 ; 5 ; 3", 9002),
    deps,
  );
  assert.equal(result.status, "poll_created");
  assert.equal(calls[0].type, "quiz");
  assert.deepEqual(calls[0].options, [
    { text: "4" },
    { text: "5" },
    { text: "3" },
  ]);
  assert.deepEqual(calls[0].correct_option_ids, [0]);
  assert.equal(calls[0].allows_multiple_answers, false);
});

test("rejects public users and never creates polls in group chats", async () => {
  const db = new PollD1();
  const sent = [];
  const deps = {
    now: () => NOW,
    sendMessage: async (_env, _chatId, text) => sent.push(text),
    sendPoll: async () => { throw new Error("must not send a poll"); },
  };
  const publicResult = await handleNativeTelegramUpdate(
    environment(db),
    update("/poll Q? | A ; B", 9003, 987654321),
    deps,
  );
  assert.equal(publicResult.status, "owner_only");
  assert.equal(db.deliveries.size, 0);

  const groupUpdate = {
    update_id: 9004,
    message: {
      text: "/poll Q? | A ; B",
      from: { id: OWNER_ID },
      chat: { id: -100123, type: "group" },
    },
  };
  assert.equal((await handleNativeTelegramUpdate(environment(db), groupUpdate, deps)).status, "ignored");
  assert.equal(db.deliveries.size, 0);
  assert.ok(sent.length >= 1);
});

test("quarantines ambiguous delivery and never automatically repeats a poll", async () => {
  const db = new PollD1();
  const env = environment(db);
  let attempts = 0;
  const sent = [];
  const deps = {
    now: () => NOW,
    sendPoll: async () => {
      attempts += 1;
      throw new Error("network timeout");
    },
    sendMessage: async (_env, _chatId, text) => sent.push(text),
  };
  const first = await handleNativeTelegramUpdate(env, update("/poll Q? | A ; B", 9005), deps);
  assert.equal(first.status, "poll_delivery_unknown");
  assert.equal(db.deliveries.get(9005).status, "failed");
  assert.equal(db.deliveries.get(9005).failure_reason, "delivery_unknown");

  const retry = await handleNativeTelegramUpdate(env, update("/poll Q? | A ; B", 9005), deps);
  assert.equal(retry.status, "poll_not_resent");
  assert.equal(attempts, 1);
  assert.ok(sent.some(text => text.includes("نتیجه ارسال قبلی قطعی نیست")));
});

test("does not reuse one Telegram update ID for different poll content", async () => {
  const db = new PollD1();
  const env = environment(db);
  const sentPolls = [];
  const sentMessages = [];
  const deps = {
    now: () => NOW,
    sendPoll: async (_env, payload) => {
      sentPolls.push(payload);
      return { message_id: 503 };
    },
    sendMessage: async (_env, _chatId, text) => sentMessages.push(text),
  };
  assert.equal((await handleNativeTelegramUpdate(env, update("/poll Q? | A ; B", 9006), deps)).status, "poll_created");
  assert.equal((await handleNativeTelegramUpdate(env, update("/poll Different? | X ; Y", 9006), deps)).status, "poll_conflict");
  assert.equal(sentPolls.length, 1);
  assert.ok(sentMessages.some(text => text.includes("محتوای متفاوت")));
});

test("native Telegram poll sender uses sendPoll with manual redirects", async () => {
  const previousFetch = globalThis.fetch;
  const calls = [];
  globalThis.fetch = async (input, init) => {
    calls.push({ url: String(input), init, payload: JSON.parse(init.body) });
    return Response.json({ ok: true, result: { message_id: 504 } });
  };
  try {
    const result = await handleNativeTelegramUpdate(
      environment(),
      update("/poll Q? | A ; B", 9007),
      { now: () => NOW },
    );
    assert.equal(result.status, "poll_created");
    assert.equal(calls.length, 1);
    assert.ok(calls[0].url.endsWith("/sendPoll"));
    assert.equal(calls[0].init.redirect, "manual");
    assert.equal(calls[0].payload.chat_id, OWNER_ID);
  } finally {
    globalThis.fetch = previousFetch;
  }
});


test("native Telegram poll sender quarantines redirects without following them", async () => {
  const db = new PollD1();
  const previousFetch = globalThis.fetch;
  const calls = [];
  globalThis.fetch = async (input, init) => {
    calls.push({ url: String(input), init });
    return new Response(null, {
      status: 302,
      headers: { location: "https://redirect.invalid/telegram" },
    });
  };
  try {
    const result = await handleNativeTelegramUpdate(
      environment(db),
      update("/poll Q? | A ; B", 9008),
      {
        now: () => NOW,
        sendMessage: async () => {},
      },
    );
    assert.equal(result.status, "poll_delivery_unknown");
    assert.equal(db.deliveries.get(9008).failure_reason, "delivery_unknown");
    assert.equal(calls.length, 1);
    assert.ok(calls[0].url.endsWith("/sendPoll"));
    assert.equal(calls[0].init.redirect, "manual");
  } finally {
    globalThis.fetch = previousFetch;
  }
});

test("owner help lists native poll and quiz commands", async () => {
  const sent = [];
  const result = await handleNativeTelegramUpdate(
    environment(),
    update("/help", 9009),
    { sendMessage: async (_env, _chatId, text) => sent.push(text) },
  );
  assert.equal(result.status, "replied");
  assert.ok(sent[0].includes("/poll پرسش | گزینه ۱ ; گزینه ۲"));
  assert.ok(sent[0].includes("/quiz پرسش | پاسخ درست ; گزینه دیگر"));
  assert.ok(sent[0].includes("/botinvite"));
  assert.ok(sent[0].includes("/inviteaudit"));
});


test("poll media validation rejects fields unsupported by the selected InputMedia type", () => {
  assert.throws(() => parseNativePollCommand("/quizmedia " + JSON.stringify({
    question: "پرسش",
    options: [
      { text: "گزینهٔ یک", media: { type: "photo", media: "telegram-photo-id", duration: 12 } },
      { text: "گزینهٔ دو" },
    ],
    correct_option_ids: [0],
  })), /رسانه گزینهٔ نظرسنجی معتبر نیست/);

  assert.throws(() => parseNativePollCommand("/pollmedia " + JSON.stringify({
    question: "پرسش",
    options: [{ text: "الف" }, { text: "ب" }],
    media: {
      type: "audio",
      media: "telegram-audio-id",
      show_caption_above_media: true,
    },
  })), /رسانهٔ توضیح نظرسنجی معتبر نیست/);

  const validVideo = parseNativePollCommand("/pollmedia " + JSON.stringify({
    question: "پرسش",
    options: [{ text: "الف" }, { text: "ب" }],
    media: {
      type: "video",
      media: "telegram-video-id",
      width: 1280,
      height: 720,
      duration: 20,
      supports_streaming: true,
      cover: "telegram-cover-id",
      start_timestamp: 2,
    },
  }));
  assert.equal(validVideo.media.supports_streaming, true);
  assert.equal(validVideo.media.cover, "telegram-cover-id");
});


test("poll media rejects unsupported fields instead of silently discarding them", () => {
  assert.throws(() => parseNativePollCommand("/pollmedia " + JSON.stringify({
    question: "پرسش",
    options: [
      { text: "الف", media: { type: "photo", media: "telegram-photo-id", unrecognized_flag: true } },
      { text: "ب" },
    ],
  })), /رسانه گزینهٔ نظرسنجی معتبر نیست/);

  assert.throws(() => parseNativePollCommand("/pollmedia " + JSON.stringify({
    question: "پرسش",
    options: [{ text: "الف" }, { text: "ب" }],
    media: { type: "location", latitude: 35.7, longitude: 51.4, heading: 90 },
  })), /رسانهٔ توضیح نظرسنجی معتبر نیست/);

  assert.throws(() => parseNativePollCommand("/pollmedia " + JSON.stringify({
    question: "پرسش",
    options: [
      { text: "الف", media: { type: "link", url: "https://example.test/", caption: "unsupported" } },
      { text: "ب" },
    ],
  })), /رسانه گزینهٔ نظرسنجی معتبر نیست/);
});

test("poll question and option entities follow custom emoji and parse-mode exclusivity rules", () => {
  const valid = parseNativePollCommand("/quizmedia " + JSON.stringify({
    question: "کدام نشان؟",
    question_entities: [{
      type: "custom_emoji",
      offset: 0,
      length: 1,
      custom_emoji_id: "123456789",
    }],
    options: [
      {
        text: "گزینهٔ ویژه",
        text_entities: [{
          type: "custom_emoji",
          offset: 0,
          length: 1,
          custom_emoji_id: "987654321",
        }],
      },
      { text: "گزینهٔ ساده" },
    ],
    correct_option_ids: [0],
    explanation: "توضیح کوتاه",
  }));
  assert.equal(valid.question_entities[0].type, "custom_emoji");
  assert.equal(valid.options[0].text_entities[0].custom_emoji_id, "987654321");

  assert.throws(() => parseNativePollCommand("/pollmedia " + JSON.stringify({
    question: "سؤال",
    options: [{
      text: "الف",
      text_entities: [{
        type: "custom_emoji",
        offset: 3,
        length: 1,
        custom_emoji_id: "987654321",
      }],
    }],
  })), /فهرست موجودیت‌های گزینه معتبر نیست/);

  assert.throws(() => parseNativePollCommand("/pollmedia " + JSON.stringify({
    question: "سؤال",
    question_entities: [{
      type: "custom_emoji",
      offset: 8,
      length: 1,
      custom_emoji_id: "123456789",
    }],
    options: [{ text: "الف" }],
  })), /فهرست موجودیت‌های سؤال فقط می‌تواند Custom Emoji داشته باشد/);

  assert.throws(() => parseNativePollCommand("/pollmedia " + JSON.stringify({
    question: "سؤال",
    question_parse_mode: "HTML",
    question_entities: [],
    options: [{ text: "الف" }],
  })), /parse_mode یا entities/);

  assert.throws(() => parseNativePollCommand("/pollmedia " + JSON.stringify({
    question: "سؤال",
    question_entities: [{
      type: "text_link",
      offset: 0,
      length: 1,
      url: "https://example.test/",
    }],
    options: [{ text: "الف" }],
  })), /فقط می‌تواند Custom Emoji/);

  assert.throws(() => parseNativePollCommand("/pollmedia " + JSON.stringify({
    question: "سؤال",
    options: [{
      text: "الف",
      text_parse_mode: "HTML",
      text_entities: [],
    }],
  })), /حالت قالب‌بندی گزینه و text_entities/);

  assert.throws(() => parseNativePollCommand("/pollmedia " + JSON.stringify({
    question: "سؤال",
    options: [{ text: "الف" }],
    explanation: "برای نظرسنجی معمولی مجاز نیست",
  })), /فقط برای \/quizmedia/);
});

test("quiz explanation is limited to 200 characters and two line feeds", () => {
  assert.throws(() => parseNativePollCommand("/quizmedia " + JSON.stringify({
    question: "سؤال",
    options: [{ text: "الف" }],
    correct_option_ids: [0],
    explanation: "الف\nب\nج\nد",
  })), /۲ خط جدید/);

  assert.throws(() => parseNativePollCommand("/quizmedia " + JSON.stringify({
    question: "سؤال",
    options: [{ text: "الف" }],
    correct_option_ids: [0],
    explanation: "x".repeat(201),
  })), /۲۰۰ نویسه/);
});
