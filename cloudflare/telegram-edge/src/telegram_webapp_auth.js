function constantTimeEqual(left, right) {
  if (typeof left !== "string" || typeof right !== "string") return false;
  const a = new TextEncoder().encode(left);
  const b = new TextEncoder().encode(right);
  let difference = a.length ^ b.length;
  const length = Math.max(a.length, b.length);
  for (let index = 0; index < length; index += 1) {
    difference |= (a[index] || 0) ^ (b[index] || 0);
  }
  return difference === 0;
}

/**
 * Validates Telegram Mini App initData using Telegram's documented HMAC scheme.
 * The raw initData must never be trusted by the browser or logged by the Worker.
 */
export async function verifyTelegramWebAppInitData(initData, env) {
  if (
    typeof initData !== "string" ||
    initData.length < 20 ||
    initData.length > 8192 ||
    typeof env?.TELEGRAM_BOT_TOKEN !== "string" ||
    !env.TELEGRAM_BOT_TOKEN ||
    !/^\d{1,20}$/.test(String(env.ALLOWED_TELEGRAM_USER_ID ?? ""))
  ) return null;

  let params;
  try {
    params = new URLSearchParams(initData);
  } catch {
    return null;
  }

  const keys = [...params.keys()];
  if (new Set(keys).size !== keys.length) return null;
  const suppliedHash = params.get("hash");
  const authDate = Number(params.get("auth_date"));
  const now = Math.floor(Date.now() / 1000);
  if (
    typeof suppliedHash !== "string" ||
    !/^[a-f0-9]{64}$/i.test(suppliedHash) ||
    !Number.isSafeInteger(authDate) ||
    authDate < now - 900 ||
    authDate > now + 60
  ) return null;

  const dataCheckString = [...params.entries()]
    .filter(([key]) => key !== "hash")
    .sort(([left], [right]) => left < right ? -1 : left > right ? 1 : 0)
    .map(([key, value]) => key + "=" + value)
    .join("\n");

  const baseKey = await crypto.subtle.importKey(
    "raw",
    new TextEncoder().encode("WebAppData"),
    { name: "HMAC", hash: "SHA-256" },
    false,
    ["sign"],
  );
  const secret = await crypto.subtle.sign(
    "HMAC",
    baseKey,
    new TextEncoder().encode(env.TELEGRAM_BOT_TOKEN),
  );
  const checkKey = await crypto.subtle.importKey(
    "raw",
    secret,
    { name: "HMAC", hash: "SHA-256" },
    false,
    ["sign"],
  );
  const digest = new Uint8Array(await crypto.subtle.sign(
    "HMAC",
    checkKey,
    new TextEncoder().encode(dataCheckString),
  ));
  const expectedHash = Array.from(digest, byte => byte.toString(16).padStart(2, "0")).join("");
  if (!constantTimeEqual(expectedHash, suppliedHash.toLowerCase())) return null;

  let user;
  try {
    user = JSON.parse(params.get("user") || "null");
  } catch {
    return null;
  }
  if (!user || typeof user !== "object" || Array.isArray(user) || !Number.isSafeInteger(user.id) || user.id <= 0) {
    return null;
  }
  if (user.id !== Number(env.ALLOWED_TELEGRAM_USER_ID)) return null;
  return { userId: user.id, authDate };
}
