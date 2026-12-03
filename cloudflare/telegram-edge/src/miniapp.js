const MAX_INIT_DATA_BYTES = 8192;
const DEFAULT_INIT_DATA_MAX_AGE_SECONDS = 24 * 60 * 60;

function safeText(value, maxLength = 64) {
  if (typeof value !== "string") return "";
  return value.replace(/[\u0000-\u001f\u007f]/g, " ").replace(/\s+/g, " ").trim().slice(0, maxLength);
}

function constantTimeHexEqual(left, right) {
  if (typeof left !== "string" || typeof right !== "string" ||
      !/^[a-f0-9]{64}$/i.test(left) || !/^[a-f0-9]{64}$/i.test(right)) return false;
  let difference = 0;
  for (let index = 0; index < 64; index += 1) {
    difference |= left.toLowerCase().charCodeAt(index) ^ right.toLowerCase().charCodeAt(index);
  }
  return difference === 0;
}

async function hmacSha256(keyBytes, messageBytes) {
  const key = await crypto.subtle.importKey("raw", keyBytes,
    { name: "HMAC", hash: "SHA-256" }, false, ["sign"]);
  return new Uint8Array(await crypto.subtle.sign("HMAC", key, messageBytes));
}

function toHex(bytes) {
  return Array.from(bytes, value => value.toString(16).padStart(2, "0")).join("");
}

export async function validateTelegramMiniAppInitData(
  initData,
  botToken,
  {
    nowSeconds = Math.floor(Date.now() / 1000),
    maxAgeSeconds = DEFAULT_INIT_DATA_MAX_AGE_SECONDS,
    futureSkewSeconds = 60,
  } = {},
) {
  if (typeof initData !== "string" || initData.length < 1 ||
      new TextEncoder().encode(initData).byteLength > MAX_INIT_DATA_BYTES ||
      typeof botToken !== "string" || !/^[0-9]{1,15}:[A-Za-z0-9_-]{20,}$/.test(botToken) ||
      !Number.isSafeInteger(nowSeconds) || !Number.isSafeInteger(maxAgeSeconds) ||
      maxAgeSeconds < 60 || maxAgeSeconds > 7 * 24 * 60 * 60 ||
      !Number.isSafeInteger(futureSkewSeconds) || futureSkewSeconds < 0 || futureSkewSeconds > 300) {
    return null;
  }

  const fields = new Map();
  for (const [key, value] of new URLSearchParams(initData).entries()) {
    if (!/^[a-z_]{1,64}$/.test(key) || fields.has(key)) return null;
    fields.set(key, value);
  }

  const suppliedHash = fields.get("hash");
  const authDateText = fields.get("auth_date");
  if (typeof suppliedHash !== "string" || !/^[a-f0-9]{64}$/i.test(suppliedHash) ||
      typeof authDateText !== "string" || !/^[0-9]{1,12}$/.test(authDateText)) return null;

  const authDate = Number(authDateText);
  if (!Number.isSafeInteger(authDate) || authDate <= 0 ||
      authDate > nowSeconds + futureSkewSeconds || nowSeconds - authDate > maxAgeSeconds) return null;

  // Telegram bot validation: HMAC keyed by "WebAppData" over the bot token,
  // then HMAC the sorted data-check string with the resulting secret.
  const secretKey = await hmacSha256(
    new TextEncoder().encode("WebAppData"),
    new TextEncoder().encode(botToken),
  );
  const dataCheckString = Array.from(fields.entries())
    .filter(([key]) => key !== "hash")
    .sort(([left], [right]) => left < right ? -1 : left > right ? 1 : 0)
    .map(([key, value]) => key + "=" + value)
    .join("\n");
  const expectedHash = toHex(await hmacSha256(secretKey, new TextEncoder().encode(dataCheckString)));
  if (!constantTimeHexEqual(suppliedHash, expectedHash)) return null;

  let rawUser;
  try { rawUser = JSON.parse(fields.get("user") || "null"); } catch { return null; }
  if (!rawUser || typeof rawUser !== "object" || Array.isArray(rawUser) ||
      !Number.isSafeInteger(rawUser.id) || rawUser.id <= 0 || rawUser.is_bot === true) return null;

  return {
    authDate,
    queryId: typeof fields.get("query_id") === "string" ? fields.get("query_id") : null,
    user: {
      id: rawUser.id,
      firstName: safeText(rawUser.first_name, 64),
      lastName: safeText(rawUser.last_name, 64) || null,
      username: typeof rawUser.username === "string" && /^[A-Za-z0-9_]{5,32}$/.test(rawUser.username)
        ? rawUser.username : null,
      languageCode: typeof rawUser.language_code === "string" && /^[A-Za-z-]{2,16}$/.test(rawUser.language_code)
        ? rawUser.language_code : null,
      isPremium: rawUser.is_premium === true,
    },
  };
}

const MINIAPP_HTML = "<!doctype html>\n<html lang=\"fa\" dir=\"rtl\">\n<head>\n<meta charset=\"utf-8\">\n<meta name=\"viewport\" content=\"width=device-width,initial-scale=1,viewport-fit=cover\">\n<meta name=\"theme-color\" content=\"#111827\">\n<meta name=\"color-scheme\" content=\"dark light\">\n<title>MR_SIAVASH_EL_AI · فضای کاری</title>\n<script src=\"https://telegram.org/js/telegram-web-app.js?65\"></script>\n<style>\n:root{color-scheme:dark;--bg:var(--tg-theme-bg-color,#111827);--panel:var(--tg-theme-secondary-bg-color,#1b2635);--text:var(--tg-theme-text-color,#f3f5f8);--muted:var(--tg-theme-hint-color,#9ba8b7);--line:rgba(148,163,184,.18);--accent:#63c8c0;--blue:#79a9e7;font-family:system-ui,-apple-system,\"Segoe UI\",sans-serif}\n*{box-sizing:border-box}body{margin:0;min-height:100vh;color:var(--text);background:radial-gradient(ellipse at 12% 0%,rgba(99,200,192,.16),transparent 38%),radial-gradient(ellipse at 100% 80%,rgba(91,133,197,.15),transparent 42%),var(--bg);padding:calc(18px + env(safe-area-inset-top)) 16px calc(22px + env(safe-area-inset-bottom))}\nmain{max-width:760px;margin:0 auto}.top{display:flex;align-items:center;justify-content:space-between;gap:12px;margin-bottom:22px}.brand{display:flex;align-items:center;gap:11px;min-width:0}.mark{width:44px;height:44px;border-radius:14px;display:grid;place-items:center;background:linear-gradient(145deg,#32485a,#1f3444);border:1px solid var(--line);font-size:15px;font-weight:850;letter-spacing:.5px}\nh1{font-size:16px;margin:0;font-weight:800}.sub{font-size:11px;color:var(--muted);margin-top:3px}.tag{font-size:10px;color:var(--accent);border:1px solid rgba(99,200,192,.32);padding:5px 9px;border-radius:999px;white-space:nowrap}\n.hero{position:relative;overflow:hidden;padding:20px;border:1px solid var(--line);border-radius:23px;background:linear-gradient(135deg,rgba(49,70,89,.85),rgba(25,36,51,.88));box-shadow:0 18px 42px rgba(0,0,0,.2)}.hero:after{content:\"\";position:absolute;width:170px;height:170px;left:-42px;top:-76px;border-radius:50%;border:1px solid rgba(121,169,231,.18);box-shadow:0 0 0 24px rgba(121,169,231,.035),0 0 0 48px rgba(121,169,231,.025)}\n.eyebrow{font-size:11px;color:var(--accent);margin-bottom:8px}.hero h2{font-size:22px;line-height:1.55;margin:0 0 7px;font-weight:850}.hero p{margin:0;max-width:470px;color:#c1ccd8;font-size:12px;line-height:1.9}\n.state{display:flex;align-items:center;gap:8px;margin-top:16px;font-size:11px;color:var(--muted)}.dot{width:7px;height:7px;border-radius:50%;background:#c9a76b;box-shadow:0 0 0 4px rgba(201,167,107,.1)}.dot.ok{background:var(--accent);box-shadow:0 0 0 4px rgba(99,200,192,.1)}\n.profile{display:flex;align-items:center;gap:12px;padding:15px;margin-top:13px;border:1px solid var(--line);border-radius:18px;background:rgba(255,255,255,.035)}.avatar{width:42px;height:42px;display:grid;place-items:center;border-radius:14px;background:linear-gradient(145deg,#52708a,#2e485e);font-weight:850}.profile strong{display:block;font-size:13px}.profile small{color:var(--muted);font-size:10px}\n.section-head{display:flex;align-items:center;justify-content:space-between;margin:24px 2px 10px}.section-head h3{margin:0;font-size:13px}.section-head span{font-size:10px;color:var(--muted)}\n.grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:10px}.tile{min-height:104px;text-align:right;padding:14px;border:1px solid var(--line);border-radius:18px;color:var(--text);background:linear-gradient(150deg,rgba(255,255,255,.065),rgba(255,255,255,.018));font:inherit}.tile:active{transform:scale(.985);border-color:rgba(99,200,192,.55)}.tile:disabled{opacity:.42}.tile .ico{font-size:18px;color:var(--accent);display:block;margin-bottom:9px}.tile strong{display:block;font-size:12px}.tile small{display:block;color:var(--muted);font-size:10px;line-height:1.7;margin-top:4px}\n.footer{margin:20px 2px 0;padding-top:13px;border-top:1px solid var(--line);display:flex;justify-content:space-between;gap:10px;color:var(--muted);font-size:10px}.notice{display:none;margin-top:12px;padding:12px;border-radius:14px;background:rgba(225,139,139,.09);border:1px solid rgba(225,139,139,.2);color:#e6aaaa;font-size:11px;line-height:1.8}.notice.show{display:block}\n@media(min-width:640px){body{padding-left:24px;padding-right:24px}.hero{padding:27px}.hero h2{font-size:26px}.grid{grid-template-columns:repeat(3,minmax(0,1fr))}}\n</style>\n</head>\n<body>\n<main>\n<header class=\"top\"><div class=\"brand\"><div class=\"mark\">EL</div><div><h1>MR_SIAVASH_EL_AI</h1><div class=\"sub\">فضای کاری هوشمند</div></div></div><span class=\"tag\">MINI APP</span></header>\n<section class=\"hero\"><div class=\"eyebrow\">PERSONAL WORKSPACE</div><h2>همه‌چیز، در یک فضای کاری</h2><p>داشبورد اختصاصی EL_AI برای دسترسی سریع به ابزارها و کنترل حساب. هویت شما پیش از نمایش اطلاعات از سمت تلگرام اعتبارسنجی می‌شود.</p><div class=\"state\"><span class=\"dot\" id=\"dot\"></span><span id=\"state\">در حال اعتبارسنجی نشست تلگرام…</span></div></section>\n<section class=\"profile\" id=\"profile\" hidden><div class=\"avatar\" id=\"avatar\">EL</div><div><strong id=\"name\">کاربر</strong><small id=\"identity\">شناسه حساب</small></div></section>\n<div class=\"notice\" id=\"notice\" role=\"status\"></div>\n<section><div class=\"section-head\"><h3>مرکز ابزارها</h3><span>فرمان‌ها در گفت‌وگوی ربات اجرا می‌شوند</span></div>\n<div class=\"grid\">\n<button class=\"tile\" data-command=\"/me\" disabled><span class=\"ico\">◉</span><strong>پروفایل من</strong><small>مشاهدهٔ مشخصات حساب</small></button>\n<button class=\"tile\" data-command=\"/stats\" disabled><span class=\"ico\">▥</span><strong>گزارش فعالیت</strong><small>آمار گفت‌وگوی شخصی</small></button>\n<button class=\"tile\" data-command=\"/tasks\" disabled><span class=\"ico\">▤</span><strong>وظایف</strong><small>مشاهده و پیگیری کارها</small></button>\n<button class=\"tile\" data-command=\"/memory\" disabled><span class=\"ico\">⌁</span><strong>حافظهٔ شخصی</strong><small>یادداشت‌ها و اطلاعات ذخیره‌شده</small></button>\n<button class=\"tile\" data-command=\"/history\" disabled><span class=\"ico\">◇</span><strong>حریم خصوصی</strong><small>کنترل آرشیو شخصی</small></button>\n<button class=\"tile\" data-command=\"/help\" disabled><span class=\"ico\">?</span><strong>راهنما</strong><small>فرمان‌ها و شیوهٔ استفاده</small></button>\n</div></section>\n<footer class=\"footer\"><span>اتصال امن · دادهٔ نشست بدون ذخیره‌سازی محلی</span><span id=\"version\">EL_AI / Workspace</span></footer>\n</main>\n<script>\n(function(){\n\"use strict\";\nvar webApp=window.Telegram&&window.Telegram.WebApp;\nvar state=document.getElementById(\"state\");\nvar dot=document.getElementById(\"dot\");\nvar notice=document.getElementById(\"notice\");\nvar tiles=Array.prototype.slice.call(document.querySelectorAll(\"[data-command]\"));\nfunction setState(message,ok){state.textContent=message;dot.classList.toggle(\"ok\",Boolean(ok));}\nfunction fail(message){setState(\"احراز هویت انجام نشد\",false);notice.textContent=message;notice.classList.add(\"show\");}\nfunction setTheme(){\n if(!webApp||!webApp.themeParams)return;\n var map={\"--tg-theme-bg-color\":\"bg_color\",\"--tg-theme-secondary-bg-color\":\"secondary_bg_color\",\"--tg-theme-text-color\":\"text_color\",\"--tg-theme-hint-color\":\"hint_color\"};\n Object.keys(map).forEach(function(variable){var value=webApp.themeParams[map[variable]];if(typeof value===\"string\"&&/^#[0-9a-f]{6}$/i.test(value))document.documentElement.style.setProperty(variable,value);});\n}\nif(!webApp){fail(\"این صفحه باید از داخل تلگرام و با دکمهٔ /app باز شود.\");return;}\nwebApp.ready();webApp.expand();setTheme();webApp.onEvent(\"themeChanged\",setTheme);\nfetch(\"/miniapp/session\",{method:\"POST\",headers:{\"X-Telegram-Init-Data\":webApp.initData||\"\",\"Content-Type\":\"application/json\"},body:\"{}\",credentials:\"omit\",cache:\"no-store\"})\n.then(function(response){if(!response.ok)throw new Error(\"session_rejected\");return response.json();})\n.then(function(result){\n if(!result||result.ok!==true||!result.user)throw new Error(\"invalid_session\");\n var user=result.user;var fullName=[user.firstName,user.lastName].filter(Boolean).join(\" \")||\"کاربر تلگرام\";\n document.getElementById(\"name\").textContent=fullName;\n document.getElementById(\"identity\").textContent=\"شناسه: \"+String(user.id)+(user.username?\" · @\"+user.username:\"\");\n document.getElementById(\"avatar\").textContent=Array.from(fullName)[0]||\"EL\";\n document.getElementById(\"profile\").hidden=false;tiles.forEach(function(tile){tile.disabled=false;});setState(\"نشست تلگرام تأیید شد\",true);\n}).catch(function(){fail(\"نشست معتبر نیست یا منقضی شده است. صفحه را از داخل گفت‌وگوی ربات دوباره باز کن.\");});\ntiles.forEach(function(tile){tile.addEventListener(\"click\",function(){\n if(!webApp||typeof webApp.sendData!==\"function\"){notice.textContent=\"برای اجرای فرمان، Mini App را از دکمهٔ صفحه‌کلید ربات باز کن.\";notice.classList.add(\"show\");return;}\n webApp.sendData(tile.getAttribute(\"data-command\"));\n});});\n})();\n</script>\n</body>\n</html>";

export function buildTelegramMiniAppHtml() {
  return MINIAPP_HTML;
}
