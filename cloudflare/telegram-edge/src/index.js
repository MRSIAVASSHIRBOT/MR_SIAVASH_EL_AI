import { authorizeNativeMessage, handleNativeBusinessCallback, handleNativeBusinessUpdate, handleNativeTelegramCallback, handleNativeTelegramUpdate, parseNativeCommand, runNativeScheduled } from "./native.js";
import { MAX_TRANSCRIPTION_AUDIO_BYTES, transcribeAudioBuffer } from "./speech_transcription.js";
import { verifyTelegramWebAppInitData } from "./telegram_webapp_auth.js";
import { buildMiniAppPage, handleMiniAppApi } from "./mini_app.js";

const MAX_BODY_BYTES = 64 * 1024;
const SAFE_NETWORK_ERROR_CODES = new Set([
  "EAI_AGAIN",
  "ENOTFOUND",
  "ECONNRESET",
  "ETIMEDOUT",
  "ECONNREFUSED",
  "EHOSTUNREACH",
  "ENETUNREACH",
  "ERR_TLS_CERT_ALTNAME_INVALID",
  "CERT_HAS_EXPIRED",
  "ERR_CERT_AUTHORITY_INVALID",
]);
const TELEGRAM_TIMEOUT_MS = 8000;
const MAX_BRIDGE_JOB_ATTEMPTS = 5;
const MAX_BRIDGE_FILE_BYTES = 20_000_000;
const MAX_BRIDGE_FRAME_HEADER_BYTES = 16 * 1024;
const BRIDGE_LEASE_SECONDS = 60;
const MAX_TELEGRAM_RETRY_AFTER_SECONDS = 3600;

const AUDIO_WORKBENCH_HTML = "<!doctype html>\n<html lang=\"fa\" dir=\"rtl\">\n<head>\n<meta charset=\"utf-8\">\n<meta name=\"viewport\" content=\"width=device-width,initial-scale=1,viewport-fit=cover\">\n<meta name=\"theme-color\" content=\"#111827\">\n<title>پردازش صوت فضایی | MR_SIAVASH_EL_AI</title>\n<script src=\"https://telegram.org/js/telegram-web-app.js?65\"></script>\n<style>\n:root{color-scheme:dark;font-family:Tahoma,Arial,sans-serif;background:#10151f;color:#f2f4f8}\n*{box-sizing:border-box}body{margin:0;padding:24px 18px calc(28px + env(safe-area-inset-bottom));background:radial-gradient(circle at 90% 0,#223047 0,transparent 42%),#10151f;min-height:100vh}\nmain{max-width:560px;margin:0 auto}.card{background:rgba(28,37,52,.94);border:1px solid #354256;border-radius:22px;padding:22px;box-shadow:0 18px 48px #0005}\nh1{font-size:23px;margin:0 0 8px}p{line-height:1.9;color:#b8c2d1;margin:8px 0}\n.profile{display:inline-flex;align-items:center;gap:8px;border:1px solid #61748e;border-radius:999px;padding:7px 14px;margin:12px 0;font-weight:700}\nbutton{border:0;border-radius:14px;padding:15px 20px;font-size:16px;font-weight:700;width:100%;margin-top:16px;background:#d7e3f2;color:#132033}\nbutton:disabled{opacity:.5}#status{margin-top:16px;padding:14px;border:1px solid #354256;border-radius:12px;min-height:52px;color:#dbe5f1}\nsmall{display:block;color:#9eacbd;line-height:1.8;margin-top:14px}\n</style>\n</head>\n<body>\n<main><section class=\"card\">\n<h1>پردازش آهنگ فضایی</h1>\n<p>فایل در همین گوشی پردازش می‌شود؛ نیازی به روشن‌بودن رایانه یا Windows نیست.</p>\n<div id=\"profile\" class=\"profile\">در حال بررسی انتخاب…</div>\n<p>برای شروع، فایل از ربات دریافت می‌شود، افکت انتخاب‌شده روی گوشی اعمال می‌شود و WAV نهایی به همان گفت‌وگوی تلگرام برمی‌گردد.</p>\n<button id=\"start\" type=\"button\" disabled>شروع پردازش و دریافت WAV</button>\n<div id=\"status\" role=\"status\" aria-live=\"polite\">در حال آماده‌سازی…</div>\n<small>فایل برای پردازش به سرویس ثالث ارسال نمی‌شود. سقف ورودی و خروجی ۲۰ مگابایت و سقف مدت آهنگ ۹۰ ثانیه است. کیفیت و پشتیبانی کدک به مرورگر داخلی تلگرام و گوشی بستگی دارد.</small>\n</section></main>\n<script>\n(function(){\n\"use strict\";\nvar tg=window.Telegram&&window.Telegram.WebApp;\nvar params=new URLSearchParams(location.search);\nvar requestId=params.get(\"request_id\")||\"\";\nvar profile=params.get(\"profile\")||\"\";\nvar start=document.getElementById(\"start\");\nvar status=document.getElementById(\"status\");\nvar profileBox=document.getElementById(\"profile\");\nfunction say(value){status.textContent=value}\nfunction validId(value){return /^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i.test(value)}\nif(!tg||!tg.initData||!validId(requestId)||![\"3d\",\"8d\"].includes(profile)){\n  say(\"این صفحه فقط از دکمهٔ پردازش داخل گفت‌وگوی خصوصی ربات باز می‌شود. صفحه را ببند و دوباره از ربات وارد شو.\");\n  return;\n}\ntg.ready();if(typeof tg.expand===\"function\")tg.expand();\nprofileBox.textContent=profile.toUpperCase()+\" · \"+(profile===\"3d\"?\"چرخش آرام‌تر\":\"چرخش سریع‌تر\");\nstart.disabled=false;\nfunction delayedSample(ring,index,delay){\n  var ceiling=Math.ceil(delay);\n  var lower=index-ceiling;\n  var fraction=ceiling-delay;\n  var a=lower<0?0:ring[lower%ring.length];\n  var upper=lower+1;\n  var b=upper<0?0:ring[upper%ring.length];\n  return a*(1-fraction)+b*fraction;\n}\nasync function inspectSourceDuration(blob){\n  var objectUrl=URL.createObjectURL(blob);\n  try{\n    var media=new Audio();\n    media.preload=\"metadata\";\n    var duration=await new Promise(function(resolve,reject){\n      media.onloadedmetadata=function(){resolve(media.duration)};\n      media.onerror=function(){reject(new Error(\"مرورگر نمی‌تواند metadata این قالب صوتی را بخواند.\"))};\n      media.src=objectUrl;\n    });\n    if(!Number.isFinite(duration)||duration<=0)throw new Error(\"مدت فایل صوتی قابل تشخیص نیست.\");\n    if(duration>90)throw new Error(\"مدت فایل بیشتر از سقف ۹۰ ثانیه است.\");\n    return duration;\n  }finally{\n    URL.revokeObjectURL(objectUrl);\n  }\n}\nasync function renderSpatial(buffer){\n  var channels=buffer.numberOfChannels;\n  var rate=buffer.sampleRate;\n  var frames=buffer.length;\n  if((channels!==1&&channels!==2)||rate<8000||rate>48000||frames<1||frames/rate>90){\n    throw new Error(\"این فایل باید حداکثر ۹۰ ثانیه، تک‌کاناله یا دوکاناله و با نرخ ۸ تا ۴۸ کیلوهرتز باشد.\");\n  }\n  if(frames*4+44>20000000)throw new Error(\"حجم WAV خروجی از سقف ۲۰ مگابایت بیشتر می‌شود.\");\n  var inputL=buffer.getChannelData(0);\n  var inputR=channels===2?buffer.getChannelData(1):inputL;\n  var rotation=profile===\"3d\"?12:6;\n  var wet=profile===\"3d\"?0.08:0.22;\n  var maxItd=0.00065*rate;\n  var delayA=Math.max(1,Math.floor(rate*0.037));\n  var delayB=Math.max(1,Math.floor(rate*0.061));\n  var echoSize=delayB+2;\n  var baseSize=64;\n  var baseL=new Float32Array(baseSize),baseR=new Float32Array(baseSize);\n  var dryL=new Float32Array(echoSize),dryR=new Float32Array(echoSize);\n  var output=new Float32Array(frames*2);\n  var peak=0;\n  for(var i=0;i<frames;i++){\n    var mono,side;\n    if(channels===1){mono=inputL[i];side=0}\n    else{mono=(inputL[i]+inputR[i])*0.5;side=(inputL[i]-inputR[i])*0.5}\n    mono=Math.max(-1,Math.min(1,mono));side=Math.max(-1,Math.min(1,side));\n    var pan=Math.sin(2*Math.PI*(i/rate)/rotation);\n    var magnitude=Math.abs(pan);\n    var leftBase=mono*Math.sqrt((1-pan)*0.5)+side*0.5;\n    var rightBase=mono*Math.sqrt((1+pan)*0.5)-side*0.5;\n    baseL[i%baseSize]=leftBase;baseR[i%baseSize]=rightBase;\n    var left=delayedSample(baseL,i,Math.max(pan,0)*maxItd);\n    var right=delayedSample(baseR,i,Math.max(-pan,0)*maxItd);\n    var far=1-0.30*magnitude;\n    if(pan>0)left*=far;\n    if(pan<0)right*=far;\n    dryL[i%echoSize]=left;dryR[i%echoSize]=right;\n    var reflectedLeft=0,reflectedRight=0;\n    if(wet){\n      if(i>=delayA){\n        reflectedLeft+=dryR[(i-delayA)%echoSize]*(wet*0.55);\n        reflectedRight+=dryL[(i-delayA)%echoSize]*(wet*0.55);\n      }\n      if(i>=delayB){\n        reflectedLeft+=dryL[(i-delayB)%echoSize]*(wet*0.25);\n        reflectedRight+=dryR[(i-delayB)%echoSize]*(wet*0.25);\n      }\n    }\n    left+=reflectedLeft;right+=reflectedRight;\n    output[i*2]=left;output[i*2+1]=right;\n    peak=Math.max(peak,Math.abs(left),Math.abs(right));\n    if((i&32767)===32767){\n      say(\"پردازش روی گوشی: \"+Math.round(i/frames*100)+\"٪\");\n      await new Promise(function(resolve){setTimeout(resolve,0)});\n    }\n  }\n  var scale=peak>0.98?0.98/peak:1;\n  var dataBytes=frames*4;\n  var wav=new ArrayBuffer(44+dataBytes);\n  var view=new DataView(wav);\n  function putText(offset,text){for(var j=0;j<text.length;j++)view.setUint8(offset+j,text.charCodeAt(j))}\n  putText(0,\"RIFF\");view.setUint32(4,36+dataBytes,true);putText(8,\"WAVE\");\n  putText(12,\"fmt \");view.setUint32(16,16,true);view.setUint16(20,1,true);\n  view.setUint16(22,2,true);view.setUint32(24,rate,true);\n  view.setUint32(28,rate*4,true);view.setUint16(32,4,true);\n  view.setUint16(34,16,true);putText(36,\"data\");view.setUint32(40,dataBytes,true);\n  for(var s=0;s<output.length;s++){\n    var sample=Math.max(-1,Math.min(1,output[s]*scale));\n    view.setInt16(44+s*2,sample<0?sample*32768:sample*32767,true);\n  }\n  return new Blob([wav],{type:\"audio/wav\"});\n}\nstart.addEventListener(\"click\",async function(){\n  start.disabled=true;\n  var audioContext=null;\n  try{\n    say(\"در حال دریافت فایل اصلی از ربات…\");\n    var sourceResponse=await fetch(\"/audio-workbench/source\",{\n      method:\"POST\",headers:{\"content-type\":\"application/json\"},\n      body:JSON.stringify({request_id:requestId,init_data:tg.initData})\n    });\n    if(!sourceResponse.ok)throw new Error(sourceResponse.status===401?\"اعتبار نشست تلگرام تأیید نشد؛ صفحه را از داخل ربات دوباره باز کن.\":\"دریافت فایل انجام نشد. ممکن است درخواست منقضی شده باشد.\");\n    var serverProfile=sourceResponse.headers.get(\"X-Audio-Profile\");\n    if(![\"3d\",\"8d\"].includes(serverProfile))throw new Error(\"پروفایل انتخاب‌شده از سرور معتبر نیست؛ فایل را دوباره از ربات بفرست.\");\n    profile=serverProfile;\n    profileBox.textContent=profile.toUpperCase()+\" · \"+(profile===\"3d\"?\"چرخش آرام‌تر\":\"چرخش سریع‌تر\");\n    var sourceBytes=await sourceResponse.arrayBuffer();\n    await inspectSourceDuration(new Blob([sourceBytes]));\n    say(\"در حال بازکردن فایل صوتی روی گوشی…\");\n    var AudioContextClass=window.AudioContext||window.webkitAudioContext;\n    if(!AudioContextClass)throw new Error(\"مرورگر داخلی تلگرام از پردازش صوت پشتیبانی نمی‌کند.\");\n    try{audioContext=new AudioContextClass({sampleRate:48000,latencyHint:\"playback\"})}\n    catch(_){audioContext=new AudioContextClass()}\n    var decoded=await audioContext.decodeAudioData(sourceBytes.slice(0));\n    say(\"در حال اعمال افکت \"+profile.toUpperCase()+\" روی گوشی…\");\n    var wav=await renderSpatial(decoded);\n    if(audioContext&&audioContext.close)await audioContext.close();\n    audioContext=null;\n    say(\"در حال ارسال WAV نهایی به ربات…\");\n    var outputResponse=await fetch(\"/audio-workbench/output?request_id=\"+encodeURIComponent(requestId),{\n      method:\"POST\",\n      headers:{\"content-type\":\"application/octet-stream\",\"X-Telegram-Init-Data\":tg.initData},\n      body:wav\n    });\n    if(!outputResponse.ok){\n      var errorBody=await outputResponse.json().catch(function(){return null});\n      throw new Error(errorBody&&errorBody.error===\"already_used\"?\"این درخواست قبلاً تحویل داده شده است.\": \"ارسال WAV ناموفق بود. فایل را دوباره از ربات بفرست.\");\n    }\n    say(\"فایل WAV تحویل ربات شد. پیام جدید را در همین گفت‌وگو بررسی کن.\");\n    if(tg.HapticFeedback)tg.HapticFeedback.notificationOccurred(\"success\");\n    start.textContent=\"پردازش انجام شد\";\n  }catch(error){\n    if(audioContext&&audioContext.close){try{await audioContext.close()}catch(_){}}\n    say(error&&error.message?error.message:\"پردازش صوت با خطای غیرمنتظره متوقف شد.\");\n    start.disabled=false;\n  }\n});\n})();\n</script>\n</body></html>";
const HUB_CLIENT_ID_DEFAULT = "3a1c9d72-6f84-4b35-9e21-7d0c8a6f4b52";
const TELEGRAM_WEBHOOK_PATH = "/telegram/webhook";
const CLIENT_ID_PATTERN = /^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i;

const BRIDGE_OWNER_COMMANDS = new Set([
  "/pairinfo", "/doctor", "/hub", "/tools", "/agents", "/agent", "/devices", "/deviceopen", "/devicestatus", "/tasks", "/memory", "/note", "/notes", "/memoryentry", "/memoryapprove",
  "/memorydream", "/memorycheck", "/task", "/taskstatus", "/taskprogress",
  "/taskplan", "/agentplan", "/taskplanrun", "/taskplans", "/taskplanstatus",
  "/taskplancancel", "/taskplanpause", "/taskplanresume", "/taskplanspauseall", "/taskplansresumeall", "/taskplanevaluate", "/taskresult",
  "/taskcancel", "/taskhistory", "/videoproviders", "/videoroute",
  "/videohistory", "/videostatus", "/videocancel", "/videodrafts",
  "/videorenders", "/videorendercheck", "/videorender",
  "/videorenderstatus", "/videorendercancel", "/videoscenes",
  "/videoscenestatus", "/videoscenecancel", "/videoscenehistory",
  "/videosceneexport", "/openmontage", "/openmontageimport",
]);

const NATIVE_BRIDGE_COMMANDS = new Set([
  ...[...BRIDGE_OWNER_COMMANDS].filter(command => !["/task", "/tasks", "/memory"].includes(command)),
  "/pair", "/winstatus", "/wintasks", "/winprocesses",
]);



function getTelegramWebhookUrl(env) {
  const value = env.TELEGRAM_WEBHOOK_URL;
  if (
    typeof value !== "string" ||
    value.length > 2048 ||
    value !== value.trim()
  ) {
    return null;
  }
  try {
    const url = new URL(value);
    const hostname = url.hostname.toLowerCase();
    if (
      url.protocol !== "https:" ||
      !hostname ||
      !hostname.includes(".") ||
      hostname === "localhost" ||
      hostname.endsWith(".localhost") ||
      hostname.endsWith(".local") ||
      url.username ||
      url.password ||
      url.pathname !== TELEGRAM_WEBHOOK_PATH ||
      value.includes("?") ||
      value.includes("#")
    ) {
      return null;
    }
    return `${url.origin}${url.pathname}`;
  } catch {
    return null;
  }
}

function json(data, status = 200) {
  return new Response(JSON.stringify(data), {
    status,
    headers: {
      "content-type": "application/json; charset=utf-8",
      "cache-control": "no-store",
      "x-content-type-options": "nosniff",
    },
  });
}

export function constantTimeEqual(left, right) {
  if (typeof left !== "string" || typeof right !== "string") return false;
  const a = new TextEncoder().encode(left);
  const b = new TextEncoder().encode(right);
  let difference = a.length ^ b.length;
  const length = Math.max(a.length, b.length);
  for (let i = 0; i < length; i += 1) {
    difference |= (a[i] || 0) ^ (b[i] || 0);
  }
  return difference === 0;
}

export function parseTelegramCommand(text) {
  if (typeof text !== "string") return { command: "", args: [] };
  const parts = text.trim().split(/\s+/);
  const first = parts.shift() || "";
  if (!first.startsWith("/")) return { command: "", args: [] };
  return { command: first.split("@", 1)[0].toLowerCase(), args: parts };
}

function base64UrlToBytes(value) {
  const normalized = value.replace(/-/g, "+").replace(/_/g, "/");
  const binary = atob(normalized + "=".repeat((4 - (normalized.length % 4)) % 4));
  return Uint8Array.from(binary, (character) => character.charCodeAt(0));
}

async function queueKey(env) {
  if (typeof env.QUEUE_ENCRYPTION_KEY !== "string") throw new Error("queue encryption is not configured");
  const raw = base64UrlToBytes(env.QUEUE_ENCRYPTION_KEY);
  if (raw.byteLength !== 32) throw new Error("queue encryption key must be 32 bytes");
  return crypto.subtle.importKey("raw", raw, "AES-GCM", false, ["encrypt", "decrypt"]);
}

async function encryptPayload(value, env) {
  const key = await queueKey(env);
  const iv = crypto.getRandomValues(new Uint8Array(12));
  const plaintext = new TextEncoder().encode(JSON.stringify(value));
  const ciphertext = await crypto.subtle.encrypt({ name: "AES-GCM", iv }, key, plaintext);
  return JSON.stringify({ iv: Array.from(iv), ciphertext: Array.from(new Uint8Array(ciphertext)) });
}

async function decryptPayload(value, env) {
  const record = JSON.parse(value);
  if (!Array.isArray(record.iv) || record.iv.length !== 12 || !Array.isArray(record.ciphertext)) {
    throw new Error("queued payload is invalid");
  }
  const plaintext = await crypto.subtle.decrypt(
    { name: "AES-GCM", iv: new Uint8Array(record.iv) },
    await queueKey(env),
    new Uint8Array(record.ciphertext),
  );
  return JSON.parse(new TextDecoder().decode(plaintext));
}

async function sha256Hex(value) {
  const digest = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(value));
  return Array.from(new Uint8Array(digest), (byte) => byte.toString(16).padStart(2, "0")).join("");
}

async function readBoundedJson(request) {
  const declared = Number(request.headers.get("content-length") || 0);
  if (declared > MAX_BODY_BYTES || !request.body) return { ok: false, status: declared > MAX_BODY_BYTES ? 413 : 400 };
  const reader = request.body.getReader();
  const chunks = [];
  let size = 0;
  try {
    while (true) {
      const part = await reader.read();
      if (part.done) break;
      size += part.value.byteLength;
      if (size > MAX_BODY_BYTES) {
        await reader.cancel();
        return { ok: false, status: 413 };
      }
      chunks.push(part.value);
    }
  } finally {
    reader.releaseLock();
  }
  const bytes = new Uint8Array(size);
  let offset = 0;
  for (const chunk of chunks) {
    bytes.set(chunk, offset);
    offset += chunk.byteLength;
  }
  try {
    const value = JSON.parse(new TextDecoder("utf-8", { fatal: true }).decode(bytes));
    return value && typeof value === "object" && !Array.isArray(value)
      ? { ok: true, value, bytes }
      : { ok: false, status: 400 };
  } catch {
    return { ok: false, status: 400 };
  }
}

async function sha256HexBytes(value) {
  const digest = await crypto.subtle.digest("SHA-256", value);
  return Array.from(new Uint8Array(digest), (byte) => byte.toString(16).padStart(2, "0")).join("");
}

async function readBoundedBytes(request, maximumBytes) {
  const rawLength = request.headers.get("content-length");
  if (rawLength !== null && (!/^\d+$/.test(rawLength) || Number(rawLength) > maximumBytes)) {
    return { ok: false, status: 413 };
  }
  if (!request.body) return { ok: false, status: 400 };
  const reader = request.body.getReader();
  const chunks = [];
  let size = 0;
  try {
    while (true) {
      const part = await reader.read();
      if (part.done) break;
      size += part.value.byteLength;
      if (size > maximumBytes) {
        await reader.cancel();
        return { ok: false, status: 413 };
      }
      chunks.push(part.value);
    }
  } finally {
    reader.releaseLock();
  }
  if (size === 0) return { ok: false, status: 400 };
  const bytes = new Uint8Array(size);
  let offset = 0;
  for (const chunk of chunks) {
    bytes.set(chunk, offset);
    offset += chunk.byteLength;
  }
  return { ok: true, bytes };
}

function bridgeFrame(bytes) {
  if (!(bytes instanceof Uint8Array) || bytes.byteLength < 6) return null;
  const headerLength = new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength).getUint32(0, false);
  if (headerLength < 2 || headerLength > MAX_BRIDGE_FRAME_HEADER_BYTES || 4 + headerLength >= bytes.byteLength) {
    return null;
  }
  let metadata;
  try {
    metadata = JSON.parse(new TextDecoder("utf-8", { fatal: true }).decode(bytes.subarray(4, 4 + headerLength)));
  } catch {
    return null;
  }
  if (!metadata || typeof metadata !== "object" || Array.isArray(metadata)) return null;
  return { metadata, document: bytes.subarray(4 + headerLength) };
}

function safeTelegramFilePath(value) {
  if (
    typeof value !== "string" ||
    value.length < 1 ||
    value.length > 1024 ||
    !/^[A-Za-z0-9._/-]+$/.test(value) ||
    value.startsWith("/") ||
    value.endsWith("/")
  ) return false;
  return value.split("/").every(part => part && part !== "." && part !== "..");
}

async function downloadTelegramFile(env, fileId, maxBytes = MAX_BRIDGE_FILE_BYTES) {
  if (!Number.isSafeInteger(maxBytes) || maxBytes < 1 || maxBytes > MAX_BRIDGE_FILE_BYTES) {
    throw new Error("telegram_file_size_limit_invalid");
  }
  const metadata = await telegramCall(env, "getFile", { file_id: fileId });
  if (!metadata || !safeTelegramFilePath(metadata.file_path)) {
    throw new Error("telegram_file_metadata_invalid");
  }
  if (
    metadata.file_size !== undefined &&
    (!Number.isSafeInteger(metadata.file_size) || metadata.file_size < 0 || metadata.file_size > maxBytes)
  ) {
    throw new Error("telegram_file_size_rejected");
  }
  const path = metadata.file_path.split("/").map(encodeURIComponent).join("/");
  let response;
  try {
    response = await fetch(
      `https://api.telegram.org/file/bot${env.TELEGRAM_BOT_TOKEN}/${path}`,
      {
        method: "GET",
        redirect: "manual",
        signal: AbortSignal.timeout(25_000),
        headers: { "accept-encoding": "identity" },
      },
    );
  } catch {
    throw new Error("telegram_file_download_failed");
  }
  if (response.status >= 300 && response.status < 400) {
    throw new Error("telegram_file_redirect_rejected");
  }
  if (!response.ok || !response.body) {
    throw new Error("telegram_file_download_failed");
  }
  const contentEncoding = response.headers.get("content-encoding") || "identity";
  if (!["", "identity"].includes(contentEncoding.toLowerCase())) {
    try { await response.body.cancel(); } catch { /* response is discarded */ }
    throw new Error("telegram_file_download_failed");
  }
  const declaredLength = response.headers.get("content-length");
  if (declaredLength !== null && (
    !/^\d+$/.test(declaredLength) || Number(declaredLength) > maxBytes
  )) {
    try { await response.body.cancel(); } catch { /* response is discarded */ }
    throw new Error("telegram_file_size_rejected");
  }
  const reader = response.body.getReader();
  const chunks = [];
  let size = 0;
  try {
    while (true) {
      const part = await reader.read();
      if (part.done) break;
      size += part.value.byteLength;
      if (size > maxBytes) {
        await reader.cancel();
        throw new Error("telegram_file_size_rejected");
      }
      chunks.push(part.value);
    }
  } finally {
    reader.releaseLock();
  }
  if (!size) throw new Error("telegram_file_download_empty");
  if (metadata.file_size !== undefined && size !== metadata.file_size) {
    throw new Error("telegram_file_size_mismatch");
  }
  const bytes = new Uint8Array(size);
  let offset = 0;
  for (const chunk of chunks) {
    bytes.set(chunk, offset);
    offset += chunk.byteLength;
  }
  return bytes;
}

async function signedBridgeFileResponse(env, request, bytes) {
  const timestamp = String(Math.floor(Date.now() / 1000));
  const nonce = request.headers.get("X-Bridge-Nonce") || "";
  const contentType = "application/octet-stream";
  const digest = await sha256HexBytes(bytes);
  const message = [
    timestamp,
    nonce,
    "RESPONSE",
    request.method,
    new URL(request.url).pathname,
    "200",
    contentType,
    digest,
  ].join("\n");
  const key = await crypto.subtle.importKey(
    "raw",
    new TextEncoder().encode(env.BRIDGE_SHARED_SECRET),
    { name: "HMAC", hash: "SHA-256" },
    false,
    ["sign"],
  );
  const signature = await crypto.subtle.sign("HMAC", key, new TextEncoder().encode(message));
  const signatureHex = Array.from(new Uint8Array(signature), byte => byte.toString(16).padStart(2, "0")).join("");
  return new Response(bytes, {
    status: 200,
    headers: {
      "content-type": contentType,
      "content-length": String(bytes.byteLength),
      "cache-control": "no-store",
      "x-content-type-options": "nosniff",
      "X-Bridge-Response-Timestamp": timestamp,
      "X-Bridge-Response-Nonce": nonce,
      "X-Bridge-Response-SHA256": digest,
      "X-Bridge-Response-Signature": signatureHex,
    },
  });
}

async function loadBridgeFileJob(env, payload) {
  if (
    !payload ||
    typeof payload !== "object" ||
    Array.isArray(payload) ||
    Object.keys(payload).sort().join(",") !== "job_id,lease_token"
  ) return null;
  const jobId = payload.job_id;
  const leaseToken = payload.lease_token;
  if (
    typeof jobId !== "string" ||
    !/^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i.test(jobId) ||
    typeof leaseToken !== "string" ||
    !/^[a-f0-9]{64}$/.test(leaseToken)
  ) return null;
  const leaseHash = await sha256Hex(leaseToken);
  const row = await env.DB.prepare(
    "SELECT chat_id, telegram_user_id, payload_ciphertext, output_delivered_at, output_sha256 FROM telegram_jobs WHERE job_id=? AND state='leased' AND lease_token_hash=? AND lease_until >= unixepoch() AND quarantined_at IS NULL",
  ).bind(jobId, leaseHash).first();
  if (!row || Number(row.chat_id) !== Number(row.telegram_user_id)) return null;
  let queued;
  try {
    queued = await decryptPayload(row.payload_ciphertext, env);
  } catch {
    return null;
  }
  if (
    !queued ||
    typeof queued !== "object" ||
    queued.command !== "file" ||
    !["document", "photo", "audio", "voice"].includes(queued.media_kind) ||
    typeof queued.file_id !== "string" ||
    queued.file_id.length < 1 ||
    queued.file_id.length > 1024 ||
    queued.file_id !== queued.file_id.trim() ||
    /[\s\x00-\x1f\x7f]/.test(queued.file_id) ||
    (queued.file_size !== null && queued.file_size !== undefined &&
      (!Number.isSafeInteger(queued.file_size) || queued.file_size < 0 || queued.file_size > MAX_BRIDGE_FILE_BYTES)) ||
    typeof queued.caption !== "string" ||
    queued.caption.length > 1024
  ) return null;
  return {
    jobId,
    leaseToken,
    leaseHash,
    chatId: Number(row.chat_id),
    fileId: queued.file_id,
    outputDeliveredAt: row.output_delivered_at ?? null,
    outputSha256: row.output_sha256 ?? null,
  };
}

async function bridgeDownload(env, request, payload) {
  const job = await loadBridgeFileJob(env, payload);
  if (!job) return json({ error: "file_job_not_authorized" }, 409);
  try {
    const bytes = await downloadTelegramFile(env, job.fileId);
    return await signedBridgeFileResponse(env, request, bytes);
  } catch (error) {
    const reason = [
      "telegram_file_metadata_invalid",
      "telegram_file_size_rejected",
      "telegram_file_download_failed",
      "telegram_file_redirect_rejected",
      "telegram_file_download_empty",
      "telegram_file_size_mismatch",
    ].includes(error?.message) ? error.message : "telegram_file_download_failed";
    return json({ error: reason }, reason === "telegram_file_size_rejected" ? 413 : 502);
  }
}

function bridgeOutputMime(filename, bytes) {
  const match = typeof filename === "string"
    ? filename.match(/^([A-Za-z0-9][A-Za-z0-9._-]{0,79})\.(zip|pdf|png|jpe?g|webp|wav)$/i)
    : null;
  if (!match || !(bytes instanceof Uint8Array) || !bytes.byteLength || bytes.byteLength > MAX_BRIDGE_FILE_BYTES) return null;
  const extension = match[2].toLowerCase();
  const valid = {
    zip: bytes[0] === 0x50 && bytes[1] === 0x4b && [0x03, 0x05, 0x07].includes(bytes[2]),
    pdf: new TextDecoder().decode(bytes.subarray(0, 5)) === "%PDF-",
    png: bytes.byteLength >= 8 && [137, 80, 78, 71, 13, 10, 26, 10].every((value, i) => bytes[i] === value),
    jpg: bytes[0] === 0xff && bytes[1] === 0xd8 && bytes[2] === 0xff,
    jpeg: bytes[0] === 0xff && bytes[1] === 0xd8 && bytes[2] === 0xff,
    webp: bytes.byteLength >= 12 && new TextDecoder().decode(bytes.subarray(0, 4)) === "RIFF" && new TextDecoder().decode(bytes.subarray(8, 12)) === "WEBP",
    wav: bytes.byteLength >= 44 &&
      new TextDecoder().decode(bytes.subarray(0, 4)) === "RIFF" &&
      new TextDecoder().decode(bytes.subarray(8, 12)) === "WAVE" &&
      new TextDecoder().decode(bytes.subarray(12, 16)) === "fmt " &&
      new TextDecoder().decode(bytes.subarray(36, 40)) === "data",
  };
  if (!valid[extension]) return null;
  return {
    extension,
    mime: {
      zip: "application/zip",
      pdf: "application/pdf",
      png: "image/png",
      jpg: "image/jpeg",
      jpeg: "image/jpeg",
      webp: "image/webp",
      wav: "audio/wav",
    }[extension],
  };
}

async function telegramSendDocument(env, chatId, filename, mime, bytes, caption) {
  const form = new FormData();
  form.set("chat_id", String(chatId));
  form.set("caption", caption);
  form.set("document", new Blob([bytes], { type: mime }), filename);
  let response;
  try {
    response = await fetch(`https://api.telegram.org/bot${env.TELEGRAM_BOT_TOKEN}/sendDocument`, {
      method: "POST",
      body: form,
      signal: AbortSignal.timeout(25_000),
      redirect: "manual",
    });
  } catch {
    const failure = new Error("telegram_transport_failure");
    failure.kind = "network";
    throw failure;
  }
  if (response.status >= 300 && response.status < 400) {
    const failure = new Error("telegram_redirect_rejected");
    failure.kind = "redirect_rejected";
    failure.http_status = response.status;
    throw failure;
  }
  const data = await response.json().catch(() => null);
  if (!response.ok || !data?.ok) {
    const failure = new Error("telegram_api_rejected");
    failure.kind = "api_rejected";
    failure.http_status = response.status;
    failure.telegram_error_code = Number.isInteger(data?.error_code) ? data.error_code : null;
    const retryAfter = data?.parameters?.retry_after;
    if (Number.isSafeInteger(retryAfter) && retryAfter > 0) {
      failure.retry_after_seconds = Math.min(retryAfter, MAX_TELEGRAM_RETRY_AFTER_SECONDS);
    }
    throw failure;
  }
  return data.result;
}

async function bridgeDeliver(env, bytes) {
  const frame = bridgeFrame(bytes);
  if (!frame) return json({ error: "invalid_file_frame" }, 400);
  const { metadata, document } = frame;
  if (Object.keys(metadata).sort().join(",") !== "caption,filename,job_id,lease_token,sha256") {
    return json({ error: "invalid_file_metadata" }, 400);
  }
  if (
    typeof metadata.caption !== "string" ||
    metadata.caption.length > 1024 ||
    typeof metadata.sha256 !== "string" ||
    !/^[a-f0-9]{64}$/.test(metadata.sha256)
  ) return json({ error: "invalid_file_metadata" }, 400);
  const mime = bridgeOutputMime(metadata.filename, document);
  if (!mime) return json({ error: "unsupported_or_invalid_output" }, 415);
  const digest = await sha256HexBytes(document);
  if (digest !== metadata.sha256) return json({ error: "file_digest_mismatch" }, 400);

  const job = await loadBridgeFileJob(env, {
    job_id: metadata.job_id,
    lease_token: metadata.lease_token,
  });
  if (!job) return json({ error: "file_job_not_authorized" }, 409);
  if (job.outputDeliveredAt !== null) {
    return json({
      ok: true,
      already_delivered: true,
      sha256: job.outputSha256,
    });
  }

  const claimed = await env.DB.prepare(
    "UPDATE telegram_jobs SET state='sending', updated_at=unixepoch() WHERE job_id=? AND state='leased' AND lease_token_hash=? AND lease_until >= unixepoch() AND quarantined_at IS NULL AND output_delivered_at IS NULL RETURNING chat_id",
  ).bind(job.jobId, job.leaseHash).first();
  if (!claimed) return json({ error: "file_delivery_lease_lost" }, 409);

  try {
    await telegramSendDocument(env, Number(claimed.chat_id), metadata.filename, mime.mime, document, metadata.caption);
  } catch (error) {
    const retryAfter = error?.retry_after_seconds;
    if (
      error?.kind === "api_rejected" &&
      (error.http_status === 429 || error.telegram_error_code === 429) &&
      Number.isSafeInteger(retryAfter) &&
      retryAfter > 0
    ) {
      const released = await env.DB.prepare(
        "UPDATE telegram_jobs SET state='leased', lease_until=unixepoch()+?, updated_at=unixepoch() WHERE job_id=? AND state='sending' AND lease_token_hash=? AND quarantined_at IS NULL",
      ).bind(retryAfter, job.jobId, job.leaseHash).run();
      if (Number(released.meta?.changes || 0) === 0) return json({ error: "file_delivery_lease_lost" }, 409);
      return json({ error: "telegram_rate_limited", retry_after_seconds: retryAfter }, 503);
    }
    const reason = error?.kind === "api_rejected" &&
      Number.isInteger(error.http_status) && error.http_status >= 400 && error.http_status < 500
      ? "telegram_file_api_rejected"
      : "telegram_file_delivery_unknown";
    const quarantined = await quarantineJob(env, job.jobId, job.leaseHash, "sending", reason);
    if (!quarantined) return json({ error: "file_delivery_lease_lost" }, 409);
    return json({ error: "telegram_file_delivery_quarantined" }, 502);
  }

  const saved = await env.DB.prepare(
    "UPDATE telegram_jobs SET state='leased', output_delivered_at=unixepoch(), output_sha256=?, updated_at=unixepoch() WHERE job_id=? AND state='sending' AND lease_token_hash=? AND lease_until >= unixepoch() AND quarantined_at IS NULL AND output_delivered_at IS NULL",
  ).bind(digest, job.jobId, job.leaseHash).run();
  if (Number(saved.meta?.changes || 0) === 0) {
    await quarantineJob(env, job.jobId, job.leaseHash, "sending", "telegram_file_delivery_checkpoint_unknown");
    return json({ error: "file_delivery_checkpoint_unknown" }, 502);
  }
  return json({ ok: true, already_delivered: false, sha256: digest });
}

async function bridgeRenew(env, payload) {
  if (
    !payload ||
    typeof payload !== "object" ||
    Array.isArray(payload) ||
    Object.keys(payload).sort().join(",") !== "job_id,lease_token" ||
    typeof payload.job_id !== "string" ||
    !/^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i.test(payload.job_id) ||
    typeof payload.lease_token !== "string" ||
    !/^[a-f0-9]{64}$/.test(payload.lease_token)
  ) return json({ error: "invalid_lease_renewal" }, 400);
  const leaseHash = await sha256Hex(payload.lease_token);
  const renewed = await env.DB.prepare(
    "UPDATE telegram_jobs SET lease_until=unixepoch()+?, updated_at=unixepoch() WHERE job_id=? AND state IN ('leased','sending') AND lease_token_hash=? AND lease_until >= unixepoch() AND quarantined_at IS NULL RETURNING job_id",
  ).bind(BRIDGE_LEASE_SECONDS, payload.job_id, leaseHash).first();
  if (!renewed) return json({ error: "lease_not_valid" }, 409);
  return json({ ok: true });
}

async function telegramCall(env, method, payload) {
  let response;
  try {
    response = await fetch(`https://api.telegram.org/bot${env.TELEGRAM_BOT_TOKEN}/${method}`, {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify(payload),
      signal: AbortSignal.timeout(TELEGRAM_TIMEOUT_MS),
      redirect: "manual",
    });
  } catch (error) {
    const failure = new Error("telegram_transport_failure");
    failure.stage = method;
    failure.kind = error?.name === "TimeoutError" ? "timeout" : "network";
    const cause = error && typeof error === "object" ? error.cause : null;
    const safeNetworkErrorNames = ["Error", "TypeError", "DOMException", "TimeoutError"];
    const candidateName = safeNetworkErrorNames.includes(cause?.name)
      ? cause.name
      : error && safeNetworkErrorNames.includes(error.name)
        ? error.name
        : null;
    const candidateCode = cause?.code || error?.code;
    failure.network_error_name = candidateName;
    failure.network_error_code =
      typeof candidateCode === "string" && SAFE_NETWORK_ERROR_CODES.has(candidateCode)
        ? candidateCode
        : null;
    // This boolean helps distinguish a malformed secret from outbound network failure.
    // Never log the token, its length, a prefix, or the thrown exception message.
    failure.telegram_bot_token_format_valid =
      /^[0-9]{1,15}:[A-Za-z0-9_-]{20,}$/.test(String(env.TELEGRAM_BOT_TOKEN || ""));

    throw failure;
  }
  if (response.status >= 300 && response.status < 400) {
    const failure = new Error("telegram_redirect_rejected");
    failure.stage = method;
    failure.kind = "redirect_rejected";
    failure.http_status = response.status;
    throw failure;
  }
  const data = await response.json().catch(() => null);
  if (!response.ok || !data?.ok) {
    const failure = new Error("telegram_api_rejected");
    failure.stage = method;
    failure.kind = "api_rejected";
    failure.http_status = response.status;
    failure.telegram_error_code = Number.isInteger(data?.error_code) ? data.error_code : null;
    const retryAfter = data?.parameters?.retry_after;
    if (Number.isSafeInteger(retryAfter) && retryAfter > 0) {
      failure.retry_after_seconds = Math.min(retryAfter, MAX_TELEGRAM_RETRY_AFTER_SECONDS);
    }
    throw failure;
  }
  return data.result;
}

async function sendMessage(env, chatId, text, replyMarkup = undefined) {
  const payload = {
    chat_id: chatId,
    text: String(text).slice(0, 4000),
    disable_web_page_preview: true,
  };
  if (replyMarkup !== undefined) payload.reply_markup = replyMarkup;
  await telegramCall(env, "sendMessage", payload);
}

async function registerWebhook(env) {
  const webhookUrl = getTelegramWebhookUrl(env);
  if (!webhookUrl) throw new Error("Telegram webhook URL is invalid");
  const registered = await telegramCall(env, "setWebhook", {
    url: webhookUrl,
    secret_token: env.TELEGRAM_WEBHOOK_SECRET,
    allowed_updates: env.TELEGRAM_RUNTIME_MODE === "native" && env.TELEGRAM_BUSINESS_UPDATES_ENABLED === "true"
      ? ["message", "inline_query", "callback_query", "widget_query", "business_connection", "business_message", "edited_business_message", "deleted_business_messages"]
      : ["message", "inline_query", "callback_query", "widget_query"],
    drop_pending_updates: false,
  });
  if (registered !== true) throw new Error("Telegram did not confirm webhook registration");
  const info = await telegramCall(env, "getWebhookInfo", {});
  if (info?.url !== webhookUrl) throw new Error("Telegram webhook read-back did not match");
  return info;
}

function validateTelegramEnvironment(env) {
  if (!env.TELEGRAM_BOT_TOKEN || !env.TELEGRAM_WEBHOOK_SECRET) {
    return "Telegram bot credentials are missing";
  }
  if (!getTelegramWebhookUrl(env)) return "Telegram webhook URL is invalid";
  if (!env.DB || typeof env.DB.prepare !== "function") return "D1 database binding is missing";
  if (!/^\d{1,20}$/.test(String(env.ALLOWED_TELEGRAM_USER_ID || ""))) return "Owner Telegram ID is invalid";
  if (!/^[A-Za-z0-9_-]{32,128}$/.test(String(env.TELEGRAM_WEBHOOK_SECRET))) return "Telegram webhook secret format is invalid";
  return null;
}

function validateBridgeEnvironment(env) {
  if (!env.BRIDGE_SHARED_SECRET || String(env.BRIDGE_SHARED_SECRET).length < 32) {
    return "Bridge shared secret is missing or too short";
  }
  if (!/^[A-Za-z0-9_-]{43}$/.test(String(env.QUEUE_ENCRYPTION_KEY || ""))) {
    return "Queue encryption key format is invalid";
  }
  try {
    if (base64UrlToBytes(env.QUEUE_ENCRYPTION_KEY).byteLength !== 32) {
      return "Queue encryption key must encode exactly 32 bytes";
    }
  } catch {
    return "Queue encryption key format is invalid";
  }
  return null;
}

function validateNativeEnvironment(env) {
  if (!env.NATIVE_DB || typeof env.NATIVE_DB.prepare !== "function") return "Native D1 database binding is missing";
  if (!env.AI || typeof env.AI.run !== "function") return "Workers AI binding is missing";
  if (!/^[A-Za-z0-9_-]{43}$/.test(String(env.QUEUE_ENCRYPTION_KEY || ""))) {
    return "Conversation encryption key is missing or invalid";
  }
  try {
    if (base64UrlToBytes(env.QUEUE_ENCRYPTION_KEY).byteLength !== 32) {
      return "Conversation encryption key must encode exactly 32 bytes";
    }
  } catch {
    return "Conversation encryption key is invalid";
  }
  return null;
}

async function claimUpdate(env, updateId) {
  const result = await env.DB.prepare(
    "INSERT INTO telegram_processed_updates (update_id, state, lease_until, processed_at) VALUES (?, 'processing', unixepoch()+15, NULL) ON CONFLICT(update_id) DO UPDATE SET state='processing', lease_until=unixepoch()+15 WHERE telegram_processed_updates.state != 'done' AND telegram_processed_updates.lease_until < unixepoch() RETURNING update_id",
  ).bind(updateId).first();
  if (result) return "claimed";
  const existing = await env.DB.prepare(
    "SELECT state FROM telegram_processed_updates WHERE update_id = ?",
  ).bind(updateId).first();
  return existing?.state === "done" ? "done" : "busy";
}

async function completeUpdate(env, updateId) {
  await env.DB.prepare(
    "UPDATE telegram_processed_updates SET state='done', lease_until=0, processed_at=unixepoch() WHERE update_id=?",
  ).bind(updateId).run();
}

async function releaseUpdate(env, updateId) {
  await env.DB.prepare(
    "UPDATE telegram_processed_updates SET state='retry', lease_until=unixepoch() WHERE update_id=? AND state='processing'",
  ).bind(updateId).run();
}

async function enqueueJob(env, updateId, chatId, userId, payload) {
  const encrypted = await encryptPayload(payload, env);
  const jobId = crypto.randomUUID();
  const inserted = await env.DB.prepare(
    "INSERT OR IGNORE INTO telegram_jobs (job_id, update_id, chat_id, telegram_user_id, payload_ciphertext, state, lease_until, lease_token_hash, attempts, created_at, updated_at) SELECT ?, ?, ?, ?, ?, 'pending', 0, NULL, 0, unixepoch(), unixepoch() WHERE (SELECT COUNT(*) FROM telegram_jobs WHERE quarantined_at IS NULL AND state IN ('pending','leased','sending')) < 1000",
  ).bind(jobId, updateId, chatId, userId, encrypted).run();
  if (Number(inserted.meta?.changes || 0) > 0) return true;
  const existing = await env.DB.prepare("SELECT job_id FROM telegram_jobs WHERE update_id = ?").bind(updateId).first();
  return Boolean(existing);
}

const AUDIO_CHOICE_TTL_SECONDS = 600;

async function createAudioChoice(env, update, userId, chatId, attachment) {
  const existing = await env.DB.prepare(
    "SELECT request_id, state, expires_at FROM telegram_audio_choices WHERE original_update_id = ?",
  ).bind(update.update_id).first();
  const now = Math.floor(Date.now() / 1000);
  if (existing) {
    if (existing.state === "pending" && Number(existing.expires_at) > now) {
      return existing.request_id;
    }
    return null;
  }

  const requestId = crypto.randomUUID();
  const encrypted = await encryptPayload({
    file_id: attachment.file_id,
    file_size: attachment.file_size,
    caption: attachment.caption,
    media_kind: attachment.media_kind,
  }, env);
  const inserted = await env.DB.prepare(
    "INSERT OR IGNORE INTO telegram_audio_choices " +
    "(request_id, original_update_id, chat_id, telegram_user_id, payload_ciphertext, state, selected_profile, queued_update_id, expires_at, created_at, updated_at) " +
    "VALUES (?, ?, ?, ?, ?, 'pending', NULL, NULL, unixepoch()+?, unixepoch(), unixepoch())",
  ).bind(
    requestId,
    update.update_id,
    chatId,
    userId,
    encrypted,
    AUDIO_CHOICE_TTL_SECONDS,
  ).run();
  if (Number(inserted.meta?.changes || 0) > 0) return requestId;

  // A concurrent retry may have inserted the same original update first.
  const raced = await env.DB.prepare(
    "SELECT request_id, state, expires_at FROM telegram_audio_choices WHERE original_update_id = ?",
  ).bind(update.update_id).first();
  if (raced?.state === "pending" && Number(raced.expires_at) > now) return raced.request_id;
  return null;
}

const AUDIO_TRANSCRIPTION_TTL_SECONDS = 600;

async function createAudioTranscriptionChoice(env, update, userId, chatId, attachment, requestId) {
  const encrypted = await encryptPayload({
    file_id: attachment.file_id,
    file_size: attachment.file_size,
    caption: attachment.caption,
    media_kind: attachment.media_kind,
  }, env);
  const now = Math.floor(Date.now() / 1000);
  const inserted = await env.DB.prepare(
    "INSERT OR IGNORE INTO telegram_audio_transcriptions " +
    "(request_id, original_update_id, chat_id, telegram_user_id, payload_ciphertext, state, expires_at, created_at, updated_at) " +
    "VALUES (?, ?, ?, ?, ?, 'pending', unixepoch()+?, unixepoch(), unixepoch())",
  ).bind(requestId, update.update_id, chatId, userId, encrypted, AUDIO_TRANSCRIPTION_TTL_SECONDS).run();
  if (Number(inserted.meta?.changes || 0) > 0) return true;
  const existing = await env.DB.prepare(
    "SELECT state, expires_at FROM telegram_audio_transcriptions WHERE original_update_id = ?",
  ).bind(update.update_id).first();
  return existing?.state === "pending" && Number(existing.expires_at) > now;
}

async function answerAudioChoiceCallback(env, callbackId, text, showAlert = false, deps = {}) {
  if (typeof callbackId !== "string" || callbackId.length < 1 || callbackId.length > 256) return;
  const payload = {
    callback_query_id: callbackId,
    text: String(text).slice(0, 180),
    show_alert: showAlert,
  };
  if (typeof deps.answerCallback === "function") return deps.answerCallback(env, payload);
  await telegramCall(env, "answerCallbackQuery", payload);
}

async function handleAudioChoiceCallback(env, update) {
  const callback = update?.callback_query;
  if (!callback || typeof callback !== "object") return false;
  const callbackId = callback.id;
  const data = typeof callback.data === "string" ? callback.data : "";
  const match = /^aud1:([0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}):(3d|8d)$/i.exec(data);
  if (!match) {
    if (data.startsWith("aud1:")) {
      await answerAudioChoiceCallback(env, callbackId, "این دکمه معتبر یا فعال نیست.", true);
      return true;
    }
    return false;
  }

  const requestId = match[1];
  const profile = match[2].toLowerCase();
  const userId = Number(callback.from?.id);
  const chat = callback.message?.chat;
  const chatId = Number(chat?.id);
  if (
    !Number.isSafeInteger(userId) ||
    userId !== Number(env.ALLOWED_TELEGRAM_USER_ID) ||
    chat?.type !== "private" ||
    chatId !== userId
  ) {
    await answerAudioChoiceCallback(env, callbackId, "این انتخاب فقط برای مالک و در گفت‌وگوی خصوصی مجاز است.", true);
    return true;
  }
  if (validateBridgeEnvironment(env) || !env.DB || typeof env.DB.prepare !== "function") {
    await answerAudioChoiceCallback(env, callbackId, "پردازش فایل فعلاً پیکربندی نشده است.", true);
    return true;
  }

  const choice = await env.DB.prepare(
    "SELECT request_id, chat_id, telegram_user_id, payload_ciphertext, state, selected_profile, expires_at " +
    "FROM telegram_audio_choices WHERE request_id = ?",
  ).bind(requestId).first();
  if (
    !choice ||
    Number(choice.chat_id) !== chatId ||
    Number(choice.telegram_user_id) !== userId
  ) {
    await answerAudioChoiceCallback(env, callbackId, "درخواست صوتی پیدا نشد یا به این حساب تعلق ندارد.", true);
    return true;
  }
  if (choice.state !== "pending" || Number(choice.expires_at) <= Math.floor(Date.now() / 1000)) {
    await answerAudioChoiceCallback(env, callbackId, "مهلت این انتخاب تمام شده یا قبلاً استفاده شده است.", true);
    return true;
  }

  let attachment;
  try {
    attachment = await decryptPayload(choice.payload_ciphertext, env);
  } catch {
    await answerAudioChoiceCallback(env, callbackId, "اطلاعات فایل قابل بازیابی نیست؛ فایل را دوباره بفرست.", true);
    return true;
  }
  if (
    !attachment ||
    typeof attachment !== "object" ||
    Array.isArray(attachment) ||
    Object.keys(attachment).sort().join(",") !== "caption,file_id,file_size,media_kind" ||
    !["audio", "voice"].includes(attachment.media_kind) ||
    typeof attachment.file_id !== "string" ||
    attachment.file_id.length < 1 ||
    attachment.file_id.length > 1024 ||
    attachment.file_id !== attachment.file_id.trim() ||
    /[\s\x00-\x1f\x7f]/.test(attachment.file_id) ||
    (attachment.file_size !== null &&
      (!Number.isSafeInteger(attachment.file_size) || attachment.file_size < 0 || attachment.file_size > MAX_BRIDGE_FILE_BYTES)) ||
    typeof attachment.caption !== "string" ||
    attachment.caption.length > 1024
  ) {
    await answerAudioChoiceCallback(env, callbackId, "اطلاعات فایل معتبر نیست؛ فایل را دوباره بفرست.", true);
    return true;
  }

  const claimed = await env.DB.prepare(
    "UPDATE telegram_audio_choices SET state='web_ready', selected_profile=?, queued_update_id=?, expires_at=unixepoch()+900, updated_at=unixepoch() " +
    "WHERE request_id=? AND chat_id=? AND telegram_user_id=? AND state='pending' AND expires_at>unixepoch()",
  ).bind(profile, update.update_id, requestId, chatId, userId).run();
  if (Number(claimed.meta?.changes || 0) === 0) {
    await answerAudioChoiceCallback(env, callbackId, "این درخواست هم‌اکنون استفاده شده یا منقضی است.", true);
    return true;
  }

  const webhookUrl = getTelegramWebhookUrl(env);
  if (!webhookUrl) {
    await env.DB.prepare(
      "UPDATE telegram_audio_choices SET state='expired', updated_at=unixepoch() WHERE request_id=? AND state='web_ready'",
    ).bind(requestId).run();
    await answerAudioChoiceCallback(env, callbackId, "نشانی پردازشگر تنظیم نشده است.", true);
    return true;
  }
  const workbenchUrl = new URL("/audio-workbench", new URL(webhookUrl).origin);
  workbenchUrl.searchParams.set("request_id", requestId);
  workbenchUrl.searchParams.set("profile", profile);

  await answerAudioChoiceCallback(env, callbackId, "انتخاب ثبت شد.");
  await sendMessage(
    env,
    chatId,
    "انتخاب " + profile.toUpperCase() + " ثبت شد. دکمهٔ زیر را بزن تا پردازش روی گوشی انجام شود و WAV به همین گفتگو برگردد:",
    {
      inline_keyboard: [[
        { text: "شروع پردازش " + profile.toUpperCase(), web_app: { url: workbenchUrl.toString() } },
      ]],
    },
  );
  return true;
}


export async function handleAudioTranscriptionCallback(env, update, deps = {}) {
  const callback = update?.callback_query;
  if (!callback || typeof callback !== "object") return false;
  const data = typeof callback.data === "string" ? callback.data : "";
  const match = /^stt1:([0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12})$/i.exec(data);
  if (!match) return false;

  const requestId = match[1];
  const userId = Number(callback.from?.id);
  const chat = callback.message?.chat;
  const chatId = Number(chat?.id);
  const answerCallback = async (text, showAlert = false) => {
    if (typeof deps.answerCallback === "function") {
      await deps.answerCallback(env, { callback_query_id: callback.id, text, show_alert: showAlert });
      return;
    }
    await answerAudioChoiceCallback(env, callback.id, text, showAlert);
  };
  const notify = async (text) => {
    if (typeof deps.sendMessage === "function") return deps.sendMessage(env, chatId, text);
    return sendMessage(env, chatId, text);
  };
  if (
    !Number.isSafeInteger(userId) ||
    userId !== Number(env.ALLOWED_TELEGRAM_USER_ID) ||
    chat?.type !== "private" ||
    chatId !== userId
  ) {
    await answerCallback("این تبدیل فقط برای مالک و در گفت‌وگوی خصوصی مجاز است.", true);
    return true;
  }
  if (!env.DB || typeof env.DB.prepare !== "function") {
    await answerCallback("ذخیره‌سازی امن انتخاب صوتی در دسترس نیست.", true);
    return true;
  }
  if (typeof deps.runWhisper !== "function" && (!env.AI || typeof env.AI.run !== "function")) {
    await answerCallback("سرویس تشخیص گفتار پیکربندی نشده است.", true);
    return true;
  }

  const nowSeconds = Math.floor((typeof deps.now === "function" ? deps.now() : Date.now()) / 1000);
  const choice = await env.DB.prepare(
    "SELECT request_id, chat_id, telegram_user_id, payload_ciphertext, state, expires_at " +
    "FROM telegram_audio_transcriptions WHERE request_id = ?",
  ).bind(requestId).first();
  if (
    !choice ||
    Number(choice.chat_id) !== chatId ||
    Number(choice.telegram_user_id) !== userId
  ) {
    await answerCallback("این درخواست صوتی پیدا نشد یا به این حساب تعلق ندارد.", true);
    return true;
  }
  if (choice.state !== "pending" || Number(choice.expires_at) <= nowSeconds) {
    await answerCallback("این درخواست قبلاً استفاده شده یا منقضی است.", true);
    return true;
  }

  let attachment;
  try {
    const decrypt = typeof deps.decryptPayload === "function" ? deps.decryptPayload : decryptPayload;
    attachment = await decrypt(choice.payload_ciphertext, env);
  } catch {
    await env.DB.prepare(
      "UPDATE telegram_audio_transcriptions SET state='expired', updated_at=unixepoch() WHERE request_id=? AND state='pending'",
    ).bind(requestId).run();
    await answerCallback("اطلاعات فایل قابل بازیابی نیست؛ فایل را دوباره بفرست.", true);
    return true;
  }
  const validKeys = attachment && typeof attachment === "object" && !Array.isArray(attachment)
    ? Object.keys(attachment).sort().join(",") === "caption,file_id,file_size,media_kind"
    : false;
  if (
    !validKeys ||
    !["audio", "voice"].includes(attachment.media_kind) ||
    typeof attachment.file_id !== "string" ||
    attachment.file_id.length < 1 ||
    attachment.file_id.length > 1024 ||
    attachment.file_id !== attachment.file_id.trim() ||
    /[\s\x00-\x1f\x7f]/.test(attachment.file_id) ||
    typeof attachment.caption !== "string" ||
    attachment.caption.length > 1024 ||
    (attachment.file_size !== null && (!Number.isSafeInteger(attachment.file_size) || attachment.file_size < 0))
  ) {
    await env.DB.prepare(
      "UPDATE telegram_audio_transcriptions SET state='expired', updated_at=unixepoch() WHERE request_id=? AND state='pending'",
    ).bind(requestId).run();
    await answerCallback("اطلاعات فایل صوتی معتبر نیست؛ فایل را دوباره بفرست.", true);
    return true;
  }
  if (attachment.file_size !== null && attachment.file_size > MAX_TRANSCRIPTION_AUDIO_BYTES) {
    await env.DB.prepare(
      "UPDATE telegram_audio_transcriptions SET state='expired', updated_at=unixepoch() WHERE request_id=? AND state='pending'",
    ).bind(requestId).run();
    await answerCallback("حجم فایل برای تبدیل گفتار به متن بیش از ۲ مگابایت است.", true);
    return true;
  }

  const claimed = await env.DB.prepare(
    "UPDATE telegram_audio_transcriptions SET state='processing', updated_at=unixepoch() " +
    "WHERE request_id=? AND chat_id=? AND telegram_user_id=? AND state='pending' AND expires_at>?",
  ).bind(requestId, chatId, userId, nowSeconds).run();
  if (Number(claimed.meta?.changes || 0) === 0) {
    await answerCallback("این درخواست هم‌اکنون استفاده شده یا منقضی است.", true);
    return true;
  }

  try {
    await answerCallback("در حال تبدیل گفتار به متن…");
  } catch {
    // Telegram callback acknowledgement must not strand an already-claimed request.
  }
  try {
    const download = typeof deps.downloadTelegramFile === "function"
      ? deps.downloadTelegramFile
      : downloadTelegramFile;
    const audio = await download(env, attachment.file_id, MAX_TRANSCRIPTION_AUDIO_BYTES);
    if (!(audio instanceof Uint8Array) || audio.byteLength < 1 || audio.byteLength > MAX_TRANSCRIPTION_AUDIO_BYTES) {
      throw new Error("transcription_audio_invalid");
    }
    const transcript = await transcribeAudioBuffer(env, audio, { runWhisper: deps.runWhisper });
    const completed = await env.DB.prepare(
      "UPDATE telegram_audio_transcriptions SET state='done', updated_at=unixepoch() WHERE request_id=? AND state='processing'",
    ).bind(requestId).run();
    if (Number(completed.meta?.changes || 0) !== 1) throw new Error("transcription_state_lost");
    await notify("📝 متن تشخیص‌داده‌شده از فایل صوتی:\n\n" + transcript);
  } catch {
    await env.DB.prepare(
      "UPDATE telegram_audio_transcriptions SET state='expired', updated_at=unixepoch() WHERE request_id=? AND state='processing'",
    ).bind(requestId).run();
    await notify("تبدیل این فایل انجام نشد. برای جلوگیری از پردازش تکراری، درخواست قبلی دوباره اجرا نمی‌شود؛ فایل را دوباره بفرست.");
  }
  return true;
}

function validAudioChoiceRequestId(value) {
  return typeof value === "string" &&
    /^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i.test(value);
}

function inspectSpatialWav(bytes) {
  if (!(bytes instanceof Uint8Array) || bytes.byteLength < 44 || bytes.byteLength > MAX_BRIDGE_FILE_BYTES) return null;
  const view = new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength);
  const text = (offset, length) => new TextDecoder().decode(bytes.subarray(offset, offset + length));
  if (text(0, 4) !== "RIFF" || text(8, 4) !== "WAVE" || view.getUint32(4, true) !== bytes.byteLength - 8) return null;
  let offset = 12;
  let format = null;
  let dataSize = null;
  while (offset + 8 <= bytes.byteLength) {
    const chunkName = text(offset, 4);
    const chunkSize = view.getUint32(offset + 4, true);
    const start = offset + 8;
    const end = start + chunkSize;
    if (end > bytes.byteLength) return null;
    if (chunkName === "fmt ") {
      if (chunkSize < 16) return null;
      format = {
        encoding: view.getUint16(start, true),
        channels: view.getUint16(start + 2, true),
        sampleRate: view.getUint32(start + 4, true),
        byteRate: view.getUint32(start + 8, true),
        blockAlign: view.getUint16(start + 12, true),
        bits: view.getUint16(start + 14, true),
      };
    } else if (chunkName === "data") {
      dataSize = chunkSize;
    }
    offset = end + (chunkSize & 1);
  }
  if (
    !format ||
    dataSize === null ||
    format.encoding !== 1 ||
    format.channels !== 2 ||
    format.bits !== 16 ||
    format.blockAlign !== 4 ||
    format.sampleRate < 8000 ||
    format.sampleRate > 48000 ||
    format.byteRate !== format.sampleRate * 4 ||
    dataSize < 4 ||
    dataSize % 4 !== 0 ||
    44 + dataSize !== bytes.byteLength ||
    dataSize / 4 / format.sampleRate > 90
  ) return null;
  return { sampleRate: format.sampleRate, frames: dataSize / 4 / format.sampleRate };
}

async function audioWorkbenchPage() {
  return new Response(AUDIO_WORKBENCH_HTML, {
    status: 200,
    headers: {
      "content-type": "text/html; charset=utf-8",
      "cache-control": "no-store",
      "content-security-policy": "default-src 'none'; script-src https://telegram.org 'unsafe-inline'; style-src 'unsafe-inline'; media-src blob:; connect-src 'self'; base-uri 'none'; frame-ancestors https://web.telegram.org https://*.telegram.org",
      "referrer-policy": "no-referrer",
      "x-content-type-options": "nosniff",
    },
  });
}

async function audioWorkbenchSource(request, env) {
  if (validateTelegramEnvironment(env) || !env.DB || typeof env.DB.prepare !== "function") {
    return json({ error: "service_not_configured" }, 503);
  }
  const parsed = await readBoundedJson(request);
  if (!parsed.ok) return json({ error: "invalid_payload" }, parsed.status);
  const body = parsed.value;
  if (
    Object.keys(body).sort().join(",") !== "init_data,request_id" ||
    !validAudioChoiceRequestId(body.request_id)
  ) return json({ error: "invalid_payload" }, 400);
  const session = await verifyTelegramWebAppInitData(body.init_data, env);
  if (!session) return json({ error: "unauthorized" }, 401);

  const choice = await env.DB.prepare(
    "SELECT request_id, chat_id, telegram_user_id, payload_ciphertext, state, selected_profile, expires_at " +
    "FROM telegram_audio_choices WHERE request_id=?",
  ).bind(body.request_id).first();
  if (
    !choice ||
    Number(choice.chat_id) !== session.userId ||
    Number(choice.telegram_user_id) !== session.userId ||
    Number(choice.telegram_user_id) !== Number(env.ALLOWED_TELEGRAM_USER_ID)
  ) return json({ error: "not_found" }, 404);
  if (choice.state !== "web_ready" || Number(choice.expires_at) <= Math.floor(Date.now() / 1000)) {
    return json({ error: "choice_expired_or_used" }, 409);
  }

  let attachment;
  try {
    attachment = await decryptPayload(choice.payload_ciphertext, env);
  } catch {
    return json({ error: "audio_metadata_unavailable" }, 409);
  }
  if (
    !attachment ||
    typeof attachment !== "object" ||
    Array.isArray(attachment) ||
    Object.keys(attachment).sort().join(",") !== "caption,file_id,file_size,media_kind" ||
    !["audio", "voice"].includes(attachment.media_kind) ||
    typeof attachment.file_id !== "string" ||
    attachment.file_id.length < 1 ||
    attachment.file_id.length > 1024 ||
    attachment.file_id !== attachment.file_id.trim() ||
    /[\s\x00-\x1f\x7f]/.test(attachment.file_id) ||
    (attachment.file_size !== null &&
      (!Number.isSafeInteger(attachment.file_size) || attachment.file_size < 0 || attachment.file_size > MAX_BRIDGE_FILE_BYTES))
  ) return json({ error: "audio_metadata_invalid" }, 409);

  try {
    const bytes = await downloadTelegramFile(env, attachment.file_id);
    return new Response(bytes, {
      status: 200,
      headers: {
        "content-type": "application/octet-stream",
        "content-length": String(bytes.byteLength),
        "cache-control": "no-store",
        "x-content-type-options": "nosniff",
        "X-Audio-Profile": choice.selected_profile,
      },
    });
  } catch {
    return json({ error: "telegram_file_download_failed" }, 502);
  }
}

async function audioWorkbenchOutput(request, env, requestId) {
  if (validateTelegramEnvironment(env) || !env.DB || typeof env.DB.prepare !== "function") {
    return json({ error: "service_not_configured" }, 503);
  }
  if (!validAudioChoiceRequestId(requestId)) return json({ error: "invalid_request_id" }, 400);
  const session = await verifyTelegramWebAppInitData(
    request.headers.get("X-Telegram-Init-Data") || "",
    env,
  );
  if (!session) return json({ error: "unauthorized" }, 401);
  const parsed = await readBoundedBytes(request, MAX_BRIDGE_FILE_BYTES);
  if (!parsed.ok) return json({ error: "invalid_audio_output" }, parsed.status);
  const wav = inspectSpatialWav(parsed.bytes);
  if (!wav) return json({ error: "unsupported_or_invalid_wav" }, 415);

  const choice = await env.DB.prepare(
    "SELECT chat_id, telegram_user_id, selected_profile, state, expires_at " +
    "FROM telegram_audio_choices WHERE request_id=?",
  ).bind(requestId).first();
  if (
    !choice ||
    Number(choice.chat_id) !== session.userId ||
    Number(choice.telegram_user_id) !== session.userId
  ) return json({ error: "not_found" }, 404);
  if (!["3d", "8d"].includes(choice.selected_profile)) return json({ error: "invalid_audio_profile" }, 409);
  const claimed = await env.DB.prepare(
    "UPDATE telegram_audio_choices SET state='processing', updated_at=unixepoch() " +
    "WHERE request_id=? AND chat_id=? AND telegram_user_id=? AND state='web_ready' AND expires_at>unixepoch()",
  ).bind(requestId, session.userId, session.userId).run();
  if (Number(claimed.meta?.changes || 0) === 0) return json({ error: "already_used" }, 409);

  const profile = choice.selected_profile;
  const label = profile === "3d" ? "سه‌بعدی" : "هشت‌بعدی";
  try {
    await telegramSendDocument(
      env,
      session.userId,
      "spatial-" + profile + "-" + requestId.slice(0, 8) + ".wav",
      "audio/wav",
      parsed.bytes,
      "نسخهٔ " + label + " فضایی · WAV",
    );
    await env.DB.prepare(
      "UPDATE telegram_audio_choices SET state='done', updated_at=unixepoch() WHERE request_id=? AND state='processing'",
    ).bind(requestId).run();
    return json({ ok: true, profile, sample_rate: wav.sampleRate, duration_seconds: wav.frames });
  } catch {
    await env.DB.prepare(
      "UPDATE telegram_audio_choices SET state='expired', updated_at=unixepoch() WHERE request_id=? AND state='processing'",
    ).bind(requestId).run();
    return json({ error: "telegram_delivery_failed" }, 502);
  }
}

async function readQueueSummary(env) {
  const row = await env.DB.prepare(
    "SELECT COALESCE(SUM(CASE WHEN quarantined_at IS NULL AND state IN ('pending','leased','sending') THEN 1 ELSE 0 END), 0) AS active_count, COALESCE(SUM(CASE WHEN quarantined_at IS NULL AND state='pending' THEN 1 ELSE 0 END), 0) AS pending_count, COALESCE(SUM(CASE WHEN quarantined_at IS NOT NULL THEN 1 ELSE 0 END), 0) AS quarantined_count, MIN(CASE WHEN quarantined_at IS NULL AND state='pending' THEN created_at END) AS oldest_pending_at FROM telegram_jobs",
  ).bind().first();
  const oldestRaw = row?.oldest_pending_at;
  const oldest = oldestRaw === null || oldestRaw === undefined ? null : Number(oldestRaw);
  return {
    active_count: Number(row?.active_count || 0),
    pending_count: Number(row?.pending_count || 0),
    quarantined_count: Number(row?.quarantined_count || 0),
    oldest_pending_at: Number.isSafeInteger(oldest) && oldest > 0 ? oldest : null,
  };
}


function selectTelegramAttachment(message) {
  const mediaFields = ["document", "photo", "audio", "voice"].filter(
    field => message?.[field] !== undefined && message?.[field] !== null,
  );
  if (mediaFields.length !== 1) return null;

  let metadata;
  const mediaKind = mediaFields[0];
  if (mediaKind === "photo") {
    if (!Array.isArray(message.photo) || message.photo.length < 1 || message.photo.length > 10) return null;
    const candidates = message.photo.map((item) => {
      if (!item || typeof item !== "object" || Array.isArray(item)) return null;
      const width = Number.isSafeInteger(item.width) && item.width > 0 ? item.width : 0;
      const height = Number.isSafeInteger(item.height) && item.height > 0 ? item.height : 0;
      const fileSize = Number.isSafeInteger(item.file_size) && item.file_size >= 0 ? item.file_size : 0;
      return { item, score: [fileSize, width * height] };
    });
    if (candidates.some(item => item === null)) return null;
    candidates.sort((left, right) =>
      right.score[0] - left.score[0] || right.score[1] - left.score[1]
    );
    metadata = candidates[0].item;
  } else {
    metadata = message[mediaKind];
  }

  if (!metadata || typeof metadata !== "object" || Array.isArray(metadata)) return null;
  const fileId = metadata.file_id;
  const fileSize = metadata.file_size === undefined ? null : metadata.file_size;
  if (
    typeof fileId !== "string" ||
    fileId.length < 1 ||
    fileId.length > 1024 ||
    fileId !== fileId.trim() ||
    /[\s\x00-\x1f\x7f]/.test(fileId) ||
    (fileSize !== null && (!Number.isSafeInteger(fileSize) || fileSize < 0))
  ) return null;
  const caption = typeof message.caption === "string" ? message.caption : "";
  if (caption.length > 1024 || /[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]/.test(caption)) return null;
  const audioDocument = mediaKind === "document" && (
    (typeof metadata.mime_type === "string" && metadata.mime_type.toLowerCase().startsWith("audio/")) ||
    (typeof metadata.file_name === "string" && /\.(aac|flac|m4a|mp3|ogg|opus|wav|wma)$/i.test(metadata.file_name))
  );
  return {
    file_id: fileId,
    file_size: fileSize,
    caption,
    media_kind: audioDocument ? "audio" : mediaKind,
  };
}

async function queueTelegramAttachment(env, update, userId, chatId) {
  const attachment = selectTelegramAttachment(update?.message);
  if (!attachment || chatId !== userId) {
    await sendMessage(env, chatId, "ساختار فایل معتبر نیست یا فقط پیام خصوصی مالک پذیرفته می‌شود.");
    return true;
  }
  if (attachment.file_size !== null && attachment.file_size > MAX_BRIDGE_FILE_BYTES) {
    await sendMessage(env, chatId, "حجم فایل از سقف امن ۲۰ مگابایت بیشتر است؛ فایل وارد صف نشد.");
    return true;
  }
  if (
    !env.DB ||
    typeof env.DB.prepare !== "function" ||
    !/^[A-Za-z0-9_-]{43}$/.test(String(env.QUEUE_ENCRYPTION_KEY || ""))
  ) {
    await sendMessage(env, chatId, "پردازش صوت فعلاً پیکربندی نشده است؛ فایل وارد صف نشد.");
    return true;
  }
  if (attachment.media_kind === "audio" || attachment.media_kind === "voice") {
    const requestId = await createAudioChoice(env, update, userId, chatId, attachment);
    if (!requestId) {
      await sendMessage(env, chatId, "این درخواست صوتی قبلاً استفاده شده یا مهلتش تمام شده است؛ فایل را دوباره بفرست.");
      return true;
    }
    let transcriptionAvailable = false;
    try {
      transcriptionAvailable = await createAudioTranscriptionChoice(env, update, userId, chatId, attachment, requestId);
    } catch {
      // Preserve the existing spatial-audio path if the optional STT table is unavailable.
    }
    const inlineKeyboard = [
      [
        { text: "3D", callback_data: "aud1:" + requestId + ":3d" },
        { text: "8D", callback_data: "aud1:" + requestId + ":8d" },
      ],
    ];
    if (transcriptionAvailable) inlineKeyboard.push([
      { text: "📝 تبدیل به متن", callback_data: "stt1:" + requestId },
    ]);
    await sendMessage(
      env,
      chatId,
      "فایل صوتی دریافت شد. روش پردازش را انتخاب کن:",
      { inline_keyboard: inlineKeyboard },
    );
    return true;
  }

  if (validateBridgeEnvironment(env)) {
    await sendMessage(env, chatId, "پردازش این نوع فایل به اتصال محلی نیاز دارد که فعلاً پیکربندی نشده است.");
    return true;
  }
  const queued = await enqueueJob(env, update.update_id, chatId, userId, {
    command: "file",
    file_id: attachment.file_id,
    file_size: attachment.file_size,
    caption: attachment.caption,
    media_kind: attachment.media_kind,
  });
  if (!queued) {
    await sendMessage(env, chatId, "صف اتصال محلی پر است؛ فایل ثبت نشد.");
    return true;
  }
  await sendMessage(
    env,
    chatId,
    "فایل با موفقیت در صف امن ثبت شد. پردازش روی runtime محلی EL_AI انجام می‌شود و نتیجه در همین گفتگو برمی‌گردد.",
  );
  return true;
}

async function handleNativeBridgeCommand(env, update) {
  const hasAttachment = Boolean(
    update?.message?.document || update?.message?.photo ||
    update?.message?.audio || update?.message?.voice
  );
  if (hasAttachment) {
    // All media updates are intercepted here. A non-owner attachment must not
    // fall through to the generic native AI chat handler as an empty message.
    const mediaMessage = authorizeNativeMessage(update, env.ALLOWED_TELEGRAM_USER_ID);
    if (!mediaMessage) return true;
    // Do not turn arbitrary public media updates into outbound-message work.
    if (!mediaMessage.isOwner || mediaMessage.chatId !== mediaMessage.userId) return true;
    return await queueTelegramAttachment(
      env,
      update,
      mediaMessage.userId,
      mediaMessage.chatId,
    );
  }
  const message = authorizeNativeMessage(update, env.ALLOWED_TELEGRAM_USER_ID);
  if (!message || !message.isOwner || message.chatId !== message.userId) return false;
  const { command, args } = parseNativeCommand(message.text);
  if (command === "/queue") {
    try {
      const summary = await readQueueSummary(env);
      await sendMessage(
        env,
        message.chatId,
        `وضعیت صف اتصال محلی\nدر انتظار: ${summary.pending_count}\nفعال: ${summary.active_count}\nقرنطینه: ${summary.quarantined_count}\nاین آمار وضعیت صف را نشان می‌دهد، نه آنلاین‌بودن رایانه.`,
      );
    } catch {
      await sendMessage(env, message.chatId, "خواندن وضعیت صف فعلاً ممکن نیست؛ هسته ابری ربات فعال است.");
    }
    return true;
  }
  if (!NATIVE_BRIDGE_COMMANDS.has(command)) return false;

  let payload;
  if (command === "/pair") {
    const code = args[0] || "";
    if (args.length !== 1 || !/^[A-Za-z0-9_-]{32,128}$/.test(code)) {
      await sendMessage(env, message.chatId, "روش استفاده: /pair CODE\nکد باید از صفحه جفت‌سازی مالک در HUB و به‌صورت یک‌بارمصرف دریافت شود.");
      return true;
    }
    payload = { command: "pair", pairing_code: code };
  } else {
    if (
      message.text.length > 4096 ||
      [...message.text].some((character) => {
        const code = character.codePointAt(0);
        return (code < 32 && character !== "\t") || code === 127;
      })
    ) {
      await sendMessage(env, message.chatId, "متن فرمان معتبر نیست؛ درخواست به صف افزوده نشد.");
      return true;
    }
    payload = { command: "dispatch", text: message.text };
  }

  if (validateBridgeEnvironment(env) || !env.DB || typeof env.DB.prepare !== "function") {
    await sendMessage(env, message.chatId, "اتصال صف محلی پیکربندی نشده است؛ ربات ابری همچنان فعال است.");
    return true;
  }

  const queued = await enqueueJob(
    env,
    message.updateId,
    message.chatId,
    message.userId,
    payload,
  );
  if (!queued) {
    await sendMessage(env, message.chatId, "صف اتصال محلی پر است؛ درخواست ثبت نشد. هسته ابری ربات فعال است.");
    return true;
  }
  await sendMessage(
    env,
    message.chatId,
    "درخواست در صف امن ثبت شد. پاسخ پس از اتصال مصرف‌کننده محلی EL_AI می‌رسد؛ ربات ابری در تمام این مدت فعال می‌ماند.",
  );
  return true;
}

async function handleTelegramMessage(env, update) {
  const message = update.message;
  if (!message || typeof message !== "object") return;
  const userId = Number(message.from?.id);
  const chatId = Number(message.chat?.id);
  if (message.chat?.type !== "private" || userId !== Number(env.ALLOWED_TELEGRAM_USER_ID) || !Number.isSafeInteger(chatId)) {
    return;
  }
  if (message.document || message.photo || message.audio || message.voice) {
    await queueTelegramAttachment(env, update, userId, chatId);
    return;
  }
  const text = typeof message.text === "string" ? message.text.trim() : "";
  const { command, args } = parseTelegramCommand(text);
  if (command === "/start") {
    await sendMessage(env, chatId, "سلام ✨ ربات MR_SIAVASH_EL_IR_BOT آماده است. برای اطلاعات جفت‌سازی /pairinfo و برای اتصال /pair CODE را بفرست.");
    return;
  }
  if (command === "/help") {
    await sendMessage(env, chatId, "فرمان‌ها:\n/start — شروع\n/help — راهنما\n/id — شناسه تلگرام\n/queue — وضعیت صف و درخواست‌های قرنطینه\n/doctor — بررسی امن تنظیمات و آمادگی اجرا\n/pairinfo — اطلاعات اتصال\n/pair CODE — اتصال امن به HUB\n/status و /tasks — وضعیت و فهرست کارها\n/memory QUERY — جست‌وجوی حافظه\n/note TAGS | CONTENT — ذخیره یادداشت خصوصی در Hub\n/notes [LIMIT] — فهرست یادداشت‌های خصوصی\n/task TYPE | DESCRIPTION — ثبت وظیفه\n/taskstatus ID و /taskresult ID — وضعیت و نتیجه\n/taskplan TYPE | STEPS — ساخت طرح\n/agentplan local TYPE | GOAL — پیشنهاد طرح AI\n/taskplanrun ID و /taskplanstatus ID — اجرای تأییدشده و بررسی طرح\n/taskplanspauseall CONFIRM و /taskplansresumeall CONFIRM — توقف و ادامهٔ همهٔ طرح‌ها\n/taskplanevaluate ID — ارزیابی فقط‌خواندنی شواهد نتایج\n/videoproviders و /videoroute — قابلیت‌ها و مسیر ویدئو\n/videohistory و /videostatus ID — تاریخچه و وضعیت تولید\nدسترسی هر فرمان به مجوزهای HUB وابسته است. اعلان پس‌زمینه و ارسال فایل در Bridge فعلاً فعال نیست.");
    return;
  }
  if (command === "/queue") {
    if (!env.DB || typeof env.DB.prepare !== "function") {
      await sendMessage(env, chatId, "وضعیت صف در دسترس نیست؛ پایگاه داده پیکربندی نشده است.");
      return;
    }
    try {
      const summary = await readQueueSummary(env);
      const age = summary.oldest_pending_at === null
        ? "ندارد"
        : `${Math.max(0, Math.floor(Date.now() / 1000) - summary.oldest_pending_at)} ثانیه`;
      await sendMessage(
        env,
        chatId,
        `وضعیت صف ربات:\nدر انتظار: ${summary.pending_count}\nفعال: ${summary.active_count}\nقرنطینه: ${summary.quarantined_count}\nقدیمی‌ترین درخواست: ${age}`,
      );
    } catch {
      await sendMessage(env, chatId, "خواندن وضعیت صف موقتاً ممکن نیست.");
    }
    return;
  }
  if (command === "/id") {
    await sendMessage(env, chatId, `شناسهٔ عددی تلگرام شما: ${userId}`);
    return;
  }
  if (command === "/pairinfo") {
    const clientId = String(env.HUB_CLIENT_ID || HUB_CLIENT_ID_DEFAULT);
    if (!CLIENT_ID_PATTERN.test(clientId)) {
      await sendMessage(env, chatId, "شناسهٔ کلاینت در Worker معتبر نیست؛ تنظیمات سرویس را بررسی کن.");
      return;
    }
    await sendMessage(env, chatId, `شناسه تلگرام: ${userId}\nشناسه کلاینت HUB: ${clientId}\nسطح دسترسی پیشنهادی: status:read`);
    return;
  }
  if (command === "/pair") {
    if (validateBridgeEnvironment(env)) {
      await sendMessage(env, chatId, "اتصال HUB هنوز پیکربندی نشده است؛ فرمان‌های ابری ربات مستقل از این بخش فعال می‌مانند.");
      return;
    }
    if (args.length !== 1 || args[0].length < 32 || args[0].length > 128) {
      await sendMessage(env, chatId, "فرمت صحیح: /pair کد_یک‌بارمصرف");
      return;
    }
    const queued = await enqueueJob(env, update.update_id, chatId, userId, { command: "pair", pairing_code: args[0] });
    if (!queued) await sendMessage(env, chatId, "صف درخواست‌ها موقتاً پر است؛ کمی بعد دوباره تلاش کن.");
    return;
  }
  if (BRIDGE_OWNER_COMMANDS.has(command)) {
    if (validateBridgeEnvironment(env)) {
      await sendMessage(env, chatId, "اتصال HUB هنوز پیکربندی نشده است؛ فرمان‌های ابری ربات مستقل از این بخش فعال می‌مانند.");
      return;
    }
    if (
      text.length > 4096 ||
      text !== text.trim() ||
      Array.from(text).some((character) => character.charCodeAt(0) < 32 || character.charCodeAt(0) === 127)
    ) {
      await sendMessage(env, chatId, "متن فرمان معتبر نیست یا بیش از حد طولانی است.");
      return;
    }
    const queued = await enqueueJob(env, update.update_id, chatId, userId, {
      command: "dispatch",
      text,
    });
    if (!queued) await sendMessage(env, chatId, "صف درخواست‌ها موقتاً پر است؛ کمی بعد دوباره تلاش کن.");
    return;
  }
  if (command === "/status") {
    if (validateBridgeEnvironment(env)) {
      await sendMessage(env, chatId, "اتصال HUB هنوز پیکربندی نشده است؛ فرمان‌های ابری ربات مستقل از این بخش فعال می‌مانند.");
      return;
    }
    const queued = await enqueueJob(env, update.update_id, chatId, userId, { command: "status" });
    if (!queued) await sendMessage(env, chatId, "صف درخواست‌ها موقتاً پر است؛ کمی بعد دوباره تلاش کن.");
    return;
  }
  await sendMessage(env, chatId, "این فرمان در نسخه فعلی پشتیبانی نمی‌شود. برای راهنما /help را بفرست.");
}

async function bridgeSignatureValid(request, bodyBytes, env) {
  const timestamp = request.headers.get("X-Bridge-Timestamp") || "";
  const nonce = request.headers.get("X-Bridge-Nonce") || "";
  const supplied = request.headers.get("X-Bridge-Signature") || "";
  if (!/^\d{10}$/.test(timestamp) || !/^[A-Za-z0-9_-]{20,80}$/.test(nonce) || !/^[a-f0-9]{64}$/i.test(supplied)) {
    return false;
  }
  if (Math.abs(Math.floor(Date.now() / 1000) - Number(timestamp)) > 60) return false;
  const bodyHash = await sha256HexBytes(bodyBytes);
  const message = [timestamp, nonce, request.method, new URL(request.url).pathname, bodyHash].join("\n");
  const key = await crypto.subtle.importKey(
    "raw",
    new TextEncoder().encode(env.BRIDGE_SHARED_SECRET),
    { name: "HMAC", hash: "SHA-256" },
    false,
    ["verify"],
  );
  const signatureBytes = Uint8Array.from(supplied.match(/.{2}/g), (part) => parseInt(part, 16));
  const valid = await crypto.subtle.verify("HMAC", key, signatureBytes, new TextEncoder().encode(message));
  if (!valid) return false;
  const nonceHash = await sha256Hex(nonce);
  const inserted = await env.DB.prepare(
    "INSERT INTO bridge_nonces (nonce_hash, expires_at) VALUES (?, unixepoch()+120) ON CONFLICT(nonce_hash) DO NOTHING RETURNING nonce_hash",
  ).bind(nonceHash).first();
  return Boolean(inserted);
}

async function quarantineJob(env, jobId, leaseHash, expectedState, reason) {
  const result = await env.DB.prepare(
    "UPDATE telegram_jobs SET state='pending', quarantined_at=unixepoch(), quarantine_reason=?, lease_until=0, lease_token_hash=NULL, updated_at=unixepoch() WHERE job_id=? AND state=? AND lease_token_hash=? AND quarantined_at IS NULL",
  ).bind(reason, jobId, expectedState, leaseHash).run();
  return Number(result.meta?.changes || 0) > 0;
}

const BRIDGE_HUB_STATUSES = new Set([
  "authenticated", "not_paired", "disabled", "unavailable", "scope_missing",
]);
const BRIDGE_HUB_SCOPES = new Set([
  "status:read", "tools:read", "models:read", "tasks:read", "tasks:result",
  "tasks:create", "tasks:cancel", "tasks:manage", "memory:search", "memory:write",
  "context:assemble", "video:read", "video:write", "video:analyze", "video:render", "video:cancel",
]);

function validateBridgeHubStatus(value) {
  if (!value || typeof value !== "object" || Array.isArray(value)) return null;
  const keys = Object.keys(value).sort();
  if (keys.join(",") !== "checked_at,scopes,status") return null;
  if (typeof value.status !== "string" || !BRIDGE_HUB_STATUSES.has(value.status)) return null;
  if (
    !Array.isArray(value.scopes) ||
    value.scopes.length > BRIDGE_HUB_SCOPES.size ||
    value.scopes.some(scope => typeof scope !== "string" || !BRIDGE_HUB_SCOPES.has(scope)) ||
    new Set(value.scopes).size !== value.scopes.length
  ) return null;
  if (value.status === "authenticated" && !value.scopes.includes("status:read")) return null;
  if (value.status !== "authenticated" && value.scopes.length !== 0) return null;
  if (!Number.isSafeInteger(value.checked_at) || value.checked_at < 1) return null;
  if (value.checked_at > Math.floor(Date.now() / 1000) + 60) return null;
  return { status: value.status, scopes: [...value.scopes].sort(), checked_at: value.checked_at };
}

async function bridgePull(env, hubStatus) {
  // A successful authenticated pull is the Local Bridge liveness signal.
  // It says nothing about whether the local Hub client is paired.
  await env.DB.prepare(
    "INSERT INTO bridge_runtime_status (id, last_seen_at) VALUES (1, unixepoch()) ON CONFLICT(id) DO UPDATE SET last_seen_at = excluded.last_seen_at",
  ).bind().run();

  if (hubStatus) {
    await env.DB.prepare(
      "INSERT INTO bridge_hub_status (id, status, scopes_json, checked_at) VALUES (1, ?, ?, ?) " +
      "ON CONFLICT(id) DO UPDATE SET status=excluded.status, scopes_json=excluded.scopes_json, checked_at=excluded.checked_at " +
      "WHERE excluded.checked_at >= bridge_hub_status.checked_at",
    ).bind(hubStatus.status, JSON.stringify(hubStatus.scopes), hubStatus.checked_at).run();
  }

  // A job that reached "sending" may already have been delivered. Never replay it.
  await env.DB.prepare(
    "UPDATE telegram_jobs SET state='pending', quarantined_at=unixepoch(), quarantine_reason='delivery_unknown', lease_until=0, lease_token_hash=NULL, updated_at=unixepoch() WHERE quarantined_at IS NULL AND state='sending' AND lease_until < unixepoch()",
  ).bind().run();
  await env.DB.prepare(
    "UPDATE telegram_jobs SET state='pending', quarantined_at=unixepoch(), quarantine_reason='attempt_limit_exceeded', lease_until=0, lease_token_hash=NULL, updated_at=unixepoch() WHERE quarantined_at IS NULL AND attempts >= ? AND ((state='pending' AND lease_until <= unixepoch()) OR (state='leased' AND lease_until < unixepoch()))",
  ).bind(MAX_BRIDGE_JOB_ATTEMPTS).run();

  const leaseToken = Array.from(crypto.getRandomValues(new Uint8Array(32)), (byte) => byte.toString(16).padStart(2, "0")).join("");
  const leaseHash = await sha256Hex(leaseToken);
  const job = await env.DB.prepare(
    "UPDATE telegram_jobs SET state='leased', lease_until=unixepoch()+60, lease_token_hash=?, attempts=attempts+1, updated_at=unixepoch() WHERE job_id=(SELECT job_id FROM telegram_jobs WHERE quarantined_at IS NULL AND attempts < ? AND ((state='pending' AND lease_until <= unixepoch()) OR (state='leased' AND lease_until < unixepoch())) ORDER BY created_at, job_id LIMIT 1) RETURNING job_id, chat_id, telegram_user_id, payload_ciphertext, attempts, output_delivered_at, output_sha256",
  ).bind(leaseHash, MAX_BRIDGE_JOB_ATTEMPTS).first();
  if (!job) return { job: null };
  try {
    const payload = await decryptPayload(job.payload_ciphertext, env);
    return {
      job: {
        job_id: job.job_id,
        chat_id: Number(job.chat_id),
        telegram_user_id: Number(job.telegram_user_id),
        payload,
        attempts: Number(job.attempts),
        lease_token: leaseToken,
        file_output_delivered: job.output_delivered_at !== null && job.output_delivered_at !== undefined,
        file_output_sha256: job.output_sha256 ?? null,
      },
    };
  } catch {
    await quarantineJob(env, job.job_id, leaseHash, "leased", "payload_decryption_failed");
    throw new Error("queued payload could not be decrypted");
  }
}

async function bridgeComplete(env, payload) {
  const jobId = typeof payload.job_id === "string" ? payload.job_id : "";
  const leaseToken = typeof payload.lease_token === "string" ? payload.lease_token : "";
  const reply = typeof payload.reply === "string" ? payload.reply.slice(0, 4000) : "";
  if (!jobId || leaseToken.length < 32 || !reply) return json({ error: "invalid_completion" }, 400);
  const leaseHash = await sha256Hex(leaseToken);
  const claimed = await env.DB.prepare(
    "UPDATE telegram_jobs SET state='sending', updated_at=unixepoch() WHERE job_id=? AND state='leased' AND lease_token_hash=? AND lease_until >= unixepoch() RETURNING chat_id",
  ).bind(jobId, leaseHash).first();
  if (!claimed) return json({ error: "lease_not_valid" }, 409);
  try {
    await sendMessage(env, Number(claimed.chat_id), reply);
  } catch (error) {
    const retryAfter = error?.retry_after_seconds;
    if (
      error?.kind === "api_rejected" &&
      (error.http_status === 429 || error.telegram_error_code === 429) &&
      Number.isSafeInteger(retryAfter) &&
      retryAfter > 0
    ) {
      const released = await env.DB.prepare(
        "UPDATE telegram_jobs SET state='pending', lease_until=unixepoch()+?, lease_token_hash=NULL, updated_at=unixepoch() WHERE job_id=? AND state='sending' AND lease_token_hash=? AND quarantined_at IS NULL",
      ).bind(retryAfter, jobId, leaseHash).run();
      if (Number(released.meta?.changes || 0) === 0) return json({ error: "lease_not_valid" }, 409);
      return json({ error: "telegram_rate_limited", retry_after_seconds: retryAfter }, 503);
    }

    const reason = error?.kind === "api_rejected" &&
      Number.isInteger(error.http_status) &&
      error.http_status >= 400 &&
      error.http_status < 500
      ? "telegram_api_rejected"
      : "delivery_unknown";
    const quarantined = await quarantineJob(env, jobId, leaseHash, "sending", reason);
    if (!quarantined) return json({ error: "lease_not_valid" }, 409);
    return json({ error: "telegram_delivery_quarantined", reason }, 502);
  }
  const completed = await env.DB.prepare(
    "UPDATE telegram_jobs SET state='done', lease_until=0, lease_token_hash=NULL, updated_at=unixepoch() WHERE job_id=? AND state='sending' AND lease_token_hash=? AND quarantined_at IS NULL",
  ).bind(jobId, leaseHash).run();
  if (Number(completed.meta?.changes || 0) === 0) return json({ error: "lease_not_valid" }, 409);
  return json({ ok: true });
}

export default {
  async fetch(request, env) {
    const url = new URL(request.url);
    if (request.method === "GET" && (url.pathname === "/app" || url.pathname === "/app/")) {
      return buildMiniAppPage();
    }
    if (url.pathname.startsWith("/mini-app/api/")) {
      return await handleMiniAppApi(request, env, url);
    }
    if (request.method === "GET" && url.pathname === "/audio-workbench") {
      return await audioWorkbenchPage();
    }
    if (url.pathname === "/audio-workbench/source") {
      if (request.method !== "POST") return json({ error: "method_not_allowed" }, 405);
      try {
        return await audioWorkbenchSource(request, env);
      } catch {
        return json({ error: "audio_source_unavailable" }, 502);
      }
    }
    if (url.pathname === "/audio-workbench/output") {
      if (request.method !== "POST") return json({ error: "method_not_allowed" }, 405);
      try {
        return await audioWorkbenchOutput(request, env, url.searchParams.get("request_id"));
      } catch {
        return json({ error: "audio_output_unavailable" }, 502);
      }
    }
    if (request.method === "GET" && url.pathname === "/health") {
      return json({ status: "ok", service: "mr-siavash-el-ir-bot-edge" });
    }
    if (request.method === "GET" && url.pathname === "/ready") {
      const nativeReady = env.TELEGRAM_RUNTIME_MODE !== "native" || validateNativeEnvironment(env) === null;
      const ready = validateTelegramEnvironment(env) === null && nativeReady;
      return json(
        { status: ready ? "ready" : "not_ready", service: "mr-siavash-el-ai-edge" },
        ready ? 200 : 503,
      );
    }

    if (url.pathname === "/admin/register-webhook") {
      if (request.method !== "POST") return json({ error: "method_not_allowed" }, 405);
      if (!env.WEBHOOK_SETUP_SECRET || String(env.WEBHOOK_SETUP_SECRET).length < 32) {
        return json({ error: "setup_not_configured" }, 503);
      }
      const authorization = request.headers.get("Authorization") || "";
      if (!constantTimeEqual(authorization, `Bearer ${env.WEBHOOK_SETUP_SECRET}`)) {
        return json({ error: "unauthorized" }, 401);
      }
      if (validateTelegramEnvironment(env)) return json({ error: "service_not_configured" }, 503);
      try {
        const info = await registerWebhook(env);
        return json({
          ok: true,
          webhook_registered: true,
          webhook_url: getTelegramWebhookUrl(env),
          pending_update_count: Number(info.pending_update_count || 0),
        });
      } catch (error) {
        console.error(JSON.stringify({
          event: "webhook_registration_failed",
          stage: error?.stage || "verification",
          kind: error?.kind || "unexpected",
          http_status: error?.http_status || null,
          telegram_error_code: error?.telegram_error_code || null,
          network_error_name: error?.network_error_name || null,
          network_error_code: error?.network_error_code || null,
        telegram_bot_token_format_valid: error?.telegram_bot_token_format_valid ?? null,
        }));
        return json({ error: "webhook_registration_failed", stage: error?.stage || "verification", reason: error?.kind || "unexpected" }, 502);
      }
    }

    if (url.pathname === "/telegram/webhook") {
      if (request.method !== "POST") return json({ error: "method_not_allowed" }, 405);
      const configError = validateTelegramEnvironment(env);
      const nativeConfigError = env.TELEGRAM_RUNTIME_MODE === "native"
        ? validateNativeEnvironment(env)
        : null;
      if (configError || nativeConfigError) return json({ error: "service_not_configured" }, 503);
      const receivedSecret = request.headers.get("X-Telegram-Bot-Api-Secret-Token") || "";
      if (!constantTimeEqual(receivedSecret, env.TELEGRAM_WEBHOOK_SECRET)) {
        return json({ error: "unauthorized" }, 403);
      }
      const parsed = await readBoundedJson(request);
      if (!parsed.ok) return json({ error: "invalid_payload" }, parsed.status);
      const update = parsed.value;
      if (!Number.isSafeInteger(update.update_id) || update.update_id < 0) return json({ ok: true });
      let claim;
      try {
        claim = await claimUpdate(env, update.update_id);
        if (claim === "done") return json({ ok: true, duplicate: true });
        if (claim === "busy") return json({ error: "update_in_progress" }, 503);
        if (
          update.business_connection || update.business_message ||
          update.edited_business_message || update.deleted_business_messages
        ) {
          if (env.TELEGRAM_RUNTIME_MODE === "native") {
            await handleNativeBusinessUpdate(env, update);
          }
        } else if (update.callback_query) {
          const audioHandled = await handleAudioChoiceCallback(env, update);
          const transcriptionHandled = audioHandled ? false : await handleAudioTranscriptionCallback(env, update);
          if (!audioHandled && !transcriptionHandled && env.TELEGRAM_RUNTIME_MODE === "native") {
            const businessHandled = await handleNativeBusinessCallback(env, update);
            if (!businessHandled) await handleNativeTelegramCallback(env, update);
          }
        } else if (env.TELEGRAM_RUNTIME_MODE === "native") {
          const delegated = await handleNativeBridgeCommand(env, update);
          if (!delegated) await handleNativeTelegramUpdate(env, update);
        } else if (update.inline_query) {
          // Inline queries are independent of the legacy message bridge.
          await handleNativeTelegramUpdate(env, update);
        } else {
          await handleTelegramMessage(env, update);
        }
        await completeUpdate(env, update.update_id);
        return json({ ok: true });
      } catch (error) {
        if (claim === "claimed") {
          try { await releaseUpdate(env, update.update_id); } catch { /* lease expires */ }
        }
        console.error(JSON.stringify({ event: "telegram_update_failed", update_id: update.update_id, reason: String(error?.message || "unknown").slice(0, 100) }));
        return json({ error: "temporary_failure" }, 503);
      }
    }

    if ([
      "/bridge/pull",
      "/bridge/complete",
      "/bridge/download",
      "/bridge/deliver",
      "/bridge/renew",
    ].includes(url.pathname)) {
      if (request.method !== "POST") return json({ error: "method_not_allowed" }, 405);
      if (validateBridgeEnvironment(env) || !env.DB || typeof env.DB.prepare !== "function") {
        return json({ error: "service_not_configured" }, 503);
      }
      const isBinary = url.pathname === "/bridge/deliver";
      const parsed = isBinary
        ? await readBoundedBytes(request, MAX_BRIDGE_FILE_BYTES + MAX_BRIDGE_FRAME_HEADER_BYTES + 4)
        : await readBoundedJson(request);
      if (!parsed.ok) return json({ error: "invalid_payload" }, parsed.status);
      try {
        if (!(await bridgeSignatureValid(request, parsed.bytes, env))) return json({ error: "unauthorized" }, 401);
        if (url.pathname === "/bridge/pull") {
          const hasHubStatus = Object.prototype.hasOwnProperty.call(parsed.value, "hub_status");
          const hubStatus = hasHubStatus ? validateBridgeHubStatus(parsed.value.hub_status) : null;
          if (hasHubStatus && !hubStatus) return json({ error: "invalid_hub_status" }, 400);
          return json(await bridgePull(env, hubStatus));
        }
        if (url.pathname === "/bridge/complete") return await bridgeComplete(env, parsed.value);
        if (url.pathname === "/bridge/download") return await bridgeDownload(env, request, parsed.value);
        if (url.pathname === "/bridge/deliver") return await bridgeDeliver(env, parsed.bytes);
        return await bridgeRenew(env, parsed.value);
      } catch {
        console.error(JSON.stringify({ event: "bridge_request_failed", route: url.pathname, reason: "safe_failure" }));
        return json({ error: "temporary_failure" }, 503);
      }
    }

    return json({ error: "not_found" }, 404);
  },

  async scheduled(_event, env) {
    console.log(JSON.stringify({ event: "scheduled_handler_started", cron: _event?.cron || null }));
    if (!env.DB) {
      console.error(JSON.stringify({ event: "scheduled_handler_missing_d1" }));
      return;
    }
    const webhookUrl = getTelegramWebhookUrl(env);
    if (!webhookUrl) {
      console.error(JSON.stringify({
        event: "scheduled_handler_invalid_webhook_url"
      }));
      return;
    }
    const reminderTick = _event?.cron === "* * * * *";
    if (reminderTick) {
      try {
        await env.DB.prepare("DELETE FROM telegram_audio_transcriptions WHERE expires_at < unixepoch()").run();
      } catch {
        console.error(JSON.stringify({ event: "audio_transcription_cleanup_failed" }));
      }
    }
    if (!reminderTick) {
      await Promise.all([
        env.DB.prepare("DELETE FROM telegram_processed_updates WHERE state='done' AND processed_at < unixepoch()-604800").run(),
        env.DB.prepare("DELETE FROM telegram_jobs WHERE state='done' AND updated_at < unixepoch()-604800").run(),
        env.DB.prepare("DELETE FROM bridge_nonces WHERE expires_at < unixepoch()").run(),
        env.DB.prepare("DELETE FROM telegram_audio_choices WHERE expires_at < unixepoch()-604800").run(),
      ]);
    }
    if (env.TELEGRAM_RUNTIME_MODE === "native") {
      try {
        await runNativeScheduled(env, Date.now(), {}, { cleanup: !reminderTick });
      } catch {
        console.error(JSON.stringify({ event: "native_scheduled_processing_failed" }));
      }
    }
    // The one-minute reminder trigger is the always-active health check.
    // Keep webhook registration independent of the less frequent maintenance cron.
    try {
      const info = await telegramCall(env, "getWebhookInfo", {});
      const registeredUpdates = new Set(Array.isArray(info?.allowed_updates) ? info.allowed_updates : []);
      const requiredUpdates = ["callback_query"];
      if (env.TELEGRAM_RUNTIME_MODE === "native" && env.TELEGRAM_BUSINESS_UPDATES_ENABLED === "true") {
        requiredUpdates.push("business_connection", "business_message", "edited_business_message", "deleted_business_messages");
      }
      const requiredUpdatesEnabled = requiredUpdates.every((item) => registeredUpdates.has(item));
      if (info?.url !== webhookUrl || !requiredUpdatesEnabled) {
        await registerWebhook(env);
        console.log(JSON.stringify({ event: "telegram_webhook_auto_registered" }));
      } else {
        console.log(JSON.stringify({ event: "telegram_webhook_already_registered" }));
      }
    } catch (error) {
      console.error(JSON.stringify({
        event: "telegram_webhook_auto_registration_failed",
        stage: error?.stage || "verification",
        kind: error?.kind || "unexpected",
        http_status: error?.http_status || null,
        telegram_error_code: error?.telegram_error_code || null,
        network_error_name: error?.network_error_name || null,
        network_error_code: error?.network_error_code || null,
        telegram_bot_token_format_valid:
          /^[0-9]{1,15}:[A-Za-z0-9_-]{20,}$/.test(String(env.TELEGRAM_BOT_TOKEN || "")),
      }));
    }
  },
};
