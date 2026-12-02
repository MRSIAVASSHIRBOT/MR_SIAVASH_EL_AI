import assert from "node:assert/strict";
import test from "node:test";

import {
  buildTelegramMiniAppHtml,
  validateTelegramMiniAppInitData,
} from "../src/miniapp.js";

const BOT_TOKEN = "123456:abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMN_123456";

function toHex(bytes) {
  return Array.from(new Uint8Array(bytes), value => value.toString(16).padStart(2, "0")).join("");
}

async function makeInitData(fields) {
  const values = new Map(Object.entries(fields));
  const checkString = Array.from(values.entries())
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
    new TextEncoder().encode(BOT_TOKEN),
  );
  const dataKey = await crypto.subtle.importKey(
    "raw",
    secret,
    { name: "HMAC", hash: "SHA-256" },
    false,
    ["sign"],
  );
  const hash = toHex(await crypto.subtle.sign(
    "HMAC",
    dataKey,
    new TextEncoder().encode(checkString),
  ));
  const params = new URLSearchParams();
  for (const [key, value] of values.entries()) params.set(key, value);
  params.set("hash", hash);
  return params.toString();
}

test("validates fresh Telegram Mini App initData and returns a minimal user identity", async () => {
  const now = 1_800_000_000;
  const initData = await makeInitData({
    auth_date: String(now),
    query_id: "AAEAAAGMiniAppQuery",
    user: JSON.stringify({
      id: 987654321,
      first_name: "Siavash",
      last_name: "Bot",
      username: "MR_SIAVASH_IR_BOT",
      language_code: "fa",
      is_premium: true,
    }),
  });
  const result = await validateTelegramMiniAppInitData(initData, BOT_TOKEN, {
    nowSeconds: now,
  });

  assert.deepEqual(result, {
    authDate: now,
    queryId: "AAEAAAGMiniAppQuery",
    user: {
      id: 987654321,
      firstName: "Siavash",
      lastName: "Bot",
      username: "MR_SIAVASH_IR_BOT",
      languageCode: "fa",
      isPremium: true,
    },
  });
});

test("rejects tampered, stale, future-dated and duplicate Mini App initData", async () => {
  const now = 1_800_000_000;
  const fields = {
    auth_date: String(now),
    user: JSON.stringify({ id: 987654321, first_name: "User" }),
  };
  const signed = await makeInitData(fields);
  const tampered = signed.replace("987654321", "987654322");
  const stale = await makeInitData({ ...fields, auth_date: String(now - 90_000) });
  const future = await makeInitData({ ...fields, auth_date: String(now + 600) });

  assert.equal(await validateTelegramMiniAppInitData(tampered, BOT_TOKEN, { nowSeconds: now }), null);
  assert.equal(await validateTelegramMiniAppInitData(stale, BOT_TOKEN, { nowSeconds: now }), null);
  assert.equal(await validateTelegramMiniAppInitData(future, BOT_TOKEN, { nowSeconds: now }), null);
  assert.equal(
    await validateTelegramMiniAppInitData(signed + "&auth_date=" + now, BOT_TOKEN, { nowSeconds: now }),
    null,
  );
});

test("rejects missing user, bot identities, malformed token and oversized initData", async () => {
  const now = 1_800_000_000;
  const noUser = await makeInitData({ auth_date: String(now) });
  const botUser = await makeInitData({
    auth_date: String(now),
    user: JSON.stringify({ id: 12345, is_bot: true }),
  });

  assert.equal(await validateTelegramMiniAppInitData(noUser, BOT_TOKEN, { nowSeconds: now }), null);
  assert.equal(await validateTelegramMiniAppInitData(botUser, BOT_TOKEN, { nowSeconds: now }), null);
  assert.equal(await validateTelegramMiniAppInitData(noUser, "not-a-bot-token", { nowSeconds: now }), null);
  assert.equal(await validateTelegramMiniAppInitData("x".repeat(9000), BOT_TOKEN, { nowSeconds: now }), null);
});

test("Mini App HTML uses Telegram WebApp SDK and does not trust initDataUnsafe", () => {
  const html = buildTelegramMiniAppHtml();

  assert.match(html, /telegram-web-app\\.js/);
  assert.match(html, /X-Telegram-Init-Data/);
  assert.match(html, /\\/miniapp\\/session/);
  assert.match(html, /WebApp\\.sendData/);
  assert.doesNotMatch(html, /initDataUnsafe/);
  assert.doesNotMatch(html, /localStorage|sessionStorage/);
});
