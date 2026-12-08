import assert from "node:assert/strict";
import test from "node:test";
import { createHmac } from "node:crypto";

import { verifyTelegramWebAppInitData } from "../src/telegram_webapp_auth.js";

const BOT_TOKEN = "123456789:" + "A".repeat(35);
const OWNER_ID = 123456789;
const env = { TELEGRAM_BOT_TOKEN: BOT_TOKEN, ALLOWED_TELEGRAM_USER_ID: String(OWNER_ID) };

function signedInitData(userId = OWNER_ID, authDate = Math.floor(Date.now() / 1000)) {
  const values = new URLSearchParams();
  values.set("auth_date", String(authDate));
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

test("accepts a correctly signed, fresh initData for the configured owner", async () => {
  const result = await verifyTelegramWebAppInitData(signedInitData(), env);
  assert.equal(result.userId, OWNER_ID);
  assert.ok(Number.isSafeInteger(result.authDate));
});

test("rejects expired, future, malformed, duplicate and non-owner initData", async () => {
  const now = Math.floor(Date.now() / 1000);
  assert.equal(await verifyTelegramWebAppInitData(signedInitData(OWNER_ID, now - 901), env), null);
  assert.equal(await verifyTelegramWebAppInitData(signedInitData(OWNER_ID, now + 61), env), null);
  assert.equal(await verifyTelegramWebAppInitData(signedInitData(OWNER_ID + 1), env), null);
  assert.equal(await verifyTelegramWebAppInitData(signedInitData() + "&auth_date=1", env), null);
  assert.equal(await verifyTelegramWebAppInitData("not-valid", env), null);
  assert.equal(await verifyTelegramWebAppInitData(signedInitData(), { ...env, TELEGRAM_BOT_TOKEN: "" }), null);
});
