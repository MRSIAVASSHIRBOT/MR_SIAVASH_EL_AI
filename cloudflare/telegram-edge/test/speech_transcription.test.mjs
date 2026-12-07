import assert from "node:assert/strict";
import test from "node:test";

import {
  MAX_TRANSCRIPTION_AUDIO_BYTES,
  MAX_TRANSCRIPT_CHARS,
  WHISPER_MODEL,
  transcribeAudioBuffer,
} from "../src/speech_transcription.js";
import { handleAudioTranscriptionCallback } from "../src/index.js";
import worker from "../src/index.js";

test("Whisper receives bounded audio bytes through the configured Workers AI model", async () => {
  const bytes = new Uint8Array([1, 2, 3, 4]);
  let called = null;
  const text = await transcribeAudioBuffer({
    AI: {
      async run(model, payload) {
        called = { model, payload };
        return { text: "  سلام\r\nدنیا  " };
      },
    },
  }, bytes);
  assert.equal(text, "سلام\nدنیا");
  assert.equal(called.model, WHISPER_MODEL);
  assert.deepEqual(called.payload.audio, [1, 2, 3, 4]);
});

test("Whisper rejects missing, empty, and oversized audio safely", async () => {
  await assert.rejects(() => transcribeAudioBuffer({}, new Uint8Array()), /transcription_audio_invalid/);
  await assert.rejects(
    () => transcribeAudioBuffer({}, new Uint8Array(MAX_TRANSCRIPTION_AUDIO_BYTES + 1)),
    /transcription_audio_too_large/,
  );
  await assert.rejects(() => transcribeAudioBuffer({}, new Uint8Array([1])), /workers_ai_not_configured/);
});

test("Whisper output is sanitized and bounded", async () => {
  const text = await transcribeAudioBuffer({}, new Uint8Array([1]), {
    runWhisper: async () => ({ text: "A\u0000B" + "x".repeat(MAX_TRANSCRIPT_CHARS + 40) }),
  });
  assert.equal(text.length, MAX_TRANSCRIPT_CHARS);
  assert.equal(text.slice(0, 2), "AB");
});

test("invalid or empty model output is rejected", async () => {
  await assert.rejects(
    () => transcribeAudioBuffer({}, new Uint8Array([1]), { runWhisper: async () => ({ language: "fa" }) }),
    /transcription_result_empty/,
  );
});

function createAudioChoiceDb(choice) {
  const db = { choice: { ...choice }, writes: [] };
  return {
    db,
    binding: {
      prepare(sql) {
        return {
          bind(...values) {
            return {
              async first() {
                if (sql.includes("FROM telegram_audio_transcriptions")) {
                  return db.choice ? { ...db.choice } : null;
                }
                throw new Error("unexpected first query");
              },
              async run() {
                if (sql.startsWith("UPDATE telegram_audio_transcriptions SET state='processing'")) {
                  const [requestId, chatId, userId, now] = values;
                  const row = db.choice;
                  const valid = row && row.request_id === requestId &&
                    row.chat_id === chatId && row.telegram_user_id === userId &&
                    row.state === "pending" && row.expires_at > now;
                  if (valid) row.state = "processing";
                  db.writes.push({ state: "processing", changed: valid });
                  return { meta: { changes: valid ? 1 : 0 } };
                }
                if (sql.startsWith("UPDATE telegram_audio_transcriptions SET state='done'")) {
                  if (db.choice?.state === "processing") db.choice.state = "done";
                  db.writes.push({ state: "done" });
                  return { meta: { changes: 1 } };
                }
                if (sql.startsWith("UPDATE telegram_audio_transcriptions SET state='expired'")) {
                  if (db.choice?.state === "processing" || db.choice?.state === "pending") db.choice.state = "expired";
                  db.writes.push({ state: "expired" });
                  return { meta: { changes: 1 } };
                }
                throw new Error("unexpected run query");
              },
            };
          },
        };
      },
    },
  };
}

function callbackUpdate({ userId = 123456789, chatId = userId, chatType = "private", requestId = "9a7a4fd9-b8c5-4e1b-8d15-4569a21f3456" } = {}) {
  return {
    update_id: 902,
    callback_query: {
      id: "callback-1",
      data: "stt1:" + requestId,
      from: { id: userId },
      message: { chat: { id: chatId, type: chatType } },
    },
  };
}

function makeChoice(overrides = {}) {
  return {
    request_id: "9a7a4fd9-b8c5-4e1b-8d15-4569a21f3456",
    original_update_id: 801,
    chat_id: 123456789,
    telegram_user_id: 123456789,
    payload_ciphertext: "ciphertext",
    state: "pending",
    expires_at: 2_000_000_000,
    ...overrides,
  };
}

test("owner-consented transcription is one-use and sends the transcript without persisting it", async () => {
  const { db, binding } = createAudioChoiceDb(makeChoice());
  const sent = [];
  let runs = 0;
  const handled = await handleAudioTranscriptionCallback({ DB: binding, ALLOWED_TELEGRAM_USER_ID: "123456789" }, callbackUpdate(), {
    now: () => 1_900_000_000_000,
    decryptPayload: async () => ({
      file_id: "telegram-file-id",
      file_size: 4,
      caption: "",
      media_kind: "voice",
    }),
    downloadTelegramFile: async () => new Uint8Array([1, 2, 3, 4]),
    runWhisper: async () => { runs += 1; return { text: "سلام، این یک آزمایش است." }; },
    sendMessage: async (_env, _chatId, text) => { sent.push(text); },
    answerCallback: async () => {},
  });
  assert.equal(handled, true);
  assert.equal(db.choice.state, "done");
  assert.equal(runs, 1);
  assert.equal(sent.length, 1);
  assert.match(sent[0], /سلام، این یک آزمایش است/);
  assert.equal(JSON.stringify(db.choice).includes("سلام"), false);
  assert.deepEqual(db.writes.map((item) => item.state), ["processing", "done"]);

  const replay = await handleAudioTranscriptionCallback({ DB: binding, ALLOWED_TELEGRAM_USER_ID: "123456789" }, callbackUpdate(), {
    now: () => 1_900_000_000_000,
    decryptPayload: async () => { throw new Error("must_not_decrypt"); },
    downloadTelegramFile: async () => { throw new Error("must_not_download"); },
    runWhisper: async () => { throw new Error("must_not_transcribe"); },
    sendMessage: async () => {},
    answerCallback: async () => {},
  });
  assert.equal(replay, true);
  assert.equal(runs, 1);
});

test("transcription callback refuses non-owner or non-private chats before reading audio", async () => {
  const { binding, db } = createAudioChoiceDb(makeChoice());
  const handled = await handleAudioTranscriptionCallback({ DB: binding, ALLOWED_TELEGRAM_USER_ID: "123456789" }, callbackUpdate({ userId: 555, chatId: 555 }), {
    sendMessage: async () => {},
    answerCallback: async () => {},
  });
  assert.equal(handled, true);
  assert.equal(db.writes.length, 0);
  assert.equal(db.choice.state, "pending");
});

test("oversized transcription input is rejected before download or model use", async () => {
  const { binding, db } = createAudioChoiceDb(makeChoice());
  let downloaded = false;
  const handled = await handleAudioTranscriptionCallback({ DB: binding, ALLOWED_TELEGRAM_USER_ID: "123456789" }, callbackUpdate(), {
    now: () => 1_900_000_000_000,
    decryptPayload: async () => ({
      file_id: "telegram-file-id",
      file_size: MAX_TRANSCRIPTION_AUDIO_BYTES + 1,
      caption: "",
      media_kind: "voice",
    }),
    downloadTelegramFile: async () => { downloaded = true; return new Uint8Array([1]); },
    runWhisper: async () => { throw new Error("must_not_transcribe"); },
    sendMessage: async () => {},
    answerCallback: async () => {},
  });
  assert.equal(handled, true);
  assert.equal(downloaded, false);
  assert.equal(db.choice.state, "expired");
});


test("minute maintenance removes expired encrypted transcription metadata", async () => {
  const statements = [];
  const env = {
    TELEGRAM_BOT_TOKEN: `123456789:${"A".repeat(35)}`,
    TELEGRAM_WEBHOOK_SECRET: "W".repeat(32),
    TELEGRAM_WEBHOOK_URL: "https://example.workers.dev/telegram/webhook",
    DB: {
      prepare(sql) {
        statements.push(sql);
        return { run: async () => ({ meta: { changes: 0 } }) };
      },
    },
  };
  const originalFetch = globalThis.fetch;
  globalThis.fetch = async () => Response.json({
    ok: true,
    result: {
      url: env.TELEGRAM_WEBHOOK_URL,
      allowed_updates: ["message", "inline_query", "callback_query", "widget_query"],
    },
  });
  try {
    await worker.scheduled({ cron: "* * * * *" }, env);
  } finally {
    globalThis.fetch = originalFetch;
  }
  assert.ok(statements.includes("DELETE FROM telegram_audio_transcriptions WHERE expires_at < unixepoch()"));
});
