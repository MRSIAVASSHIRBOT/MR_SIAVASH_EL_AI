export function escapeTelegramRichHtml(value) {
  return String(value ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

function safeNumber(value) {
  const number = Number(value);
  return Number.isFinite(number) && number >= 0 ? Math.floor(number) : 0;
}

function buildRichNavigationButtons() {
  return [
    '<tg-button-row align="center">',
    '<tg-button type="callback_data" style="primary" data="elai:menu">🏠 داشبورد</tg-button>',
    '<tg-button type="callback_data" data="elai:stats">📊 آمار</tg-button>',
    '<tg-button type="callback_data" data="elai:tools">✦ ابزارها</tg-button>',
    '</tg-button-row>',
  ].join('');
}

export function buildDashboardWidgetHtml() {
  // Keep this document self-contained: Telegram Widgets have no network access.
  return String.raw`<!doctype html><html lang="fa" dir="rtl"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><style>
:root{color-scheme:dark;--bg:var(--tg-theme-bg-color,#111820);--card:var(--tg-theme-secondary-bg-color,#1b2630);--text:var(--tg-theme-text-color,#f3f6fa);--muted:var(--tg-theme-hint-color,#9ba9b7);--accent:#69d5d0;--accent2:#70aef7;--line:rgba(255,255,255,.1)}
*{box-sizing:border-box}body{margin:0;padding:12px;background:radial-gradient(ellipse at 10% 0%,rgba(54,159,153,.22),transparent 42%),radial-gradient(ellipse at 95% 100%,rgba(66,125,190,.18),transparent 45%),var(--bg);color:var(--text);font:14px/1.65 system-ui,-apple-system,"Segoe UI",sans-serif}
.shell{border:1px solid var(--line);border-radius:23px;padding:15px;background:linear-gradient(145deg,rgba(40,58,66,.96),rgba(22,31,40,.96));box-shadow:0 12px 32px rgba(0,0,0,.24)}
.head{display:flex;align-items:center;gap:12px}.logo{width:48px;height:48px;border-radius:16px;background:linear-gradient(135deg,#62d4c8,#398b9c 55%,#477fc2);display:grid;place-items:center;color:#07191d;font-size:23px;font-weight:900;box-shadow:0 5px 20px rgba(72,190,183,.22)}
h1{font-size:17px;margin:0;font-weight:850}small,.muted{color:var(--muted)}.sub{font-size:11px;margin-top:1px}
.pill{margin-inline-start:auto;border:1px solid rgba(105,213,208,.35);color:var(--accent);border-radius:999px;padding:3px 9px;font-size:10px;white-space:nowrap}
.welcome{margin:16px 0 12px;padding:12px;border-radius:16px;background:linear-gradient(110deg,rgba(83,190,181,.18),rgba(87,147,211,.13));border:1px solid rgba(105,213,208,.16)}
.welcome strong{font-size:15px}.welcome p{margin:2px 0 0;color:var(--muted);font-size:11px}
.grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:9px}
button{border:1px solid var(--line);border-radius:15px;text-align:right;padding:11px 12px;background:linear-gradient(145deg,rgba(255,255,255,.055),rgba(255,255,255,.015));color:var(--text);font:inherit;min-height:75px}
button:active{transform:scale(.985);border-color:var(--accent)}button b{display:block;font-size:13px}button span{display:block;color:var(--muted);font-size:10px;line-height:1.55;margin-top:3px}.ico{font-size:18px;margin-left:5px}
.viewer{margin-top:11px;padding:10px;border:1px solid var(--line);border-radius:15px;background:rgba(255,255,255,.025)}.viewerGrid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:8px}.viewerGrid button{min-height:38px;text-align:center;padding:7px}.viewerState{font-size:10px;color:var(--muted);margin-top:6px}
.result{display:none;margin-top:12px;padding:12px;border:1px solid rgba(112,174,247,.28);background:rgba(48,85,119,.15);border-radius:15px;overflow-wrap:anywhere}.result.show{display:block}.result h2{font-size:13px;margin:0 0 7px}.result p{margin:4px 0;font-size:12px}.actions{display:flex;gap:8px;margin-top:12px}.actions button{min-height:40px;flex:1;text-align:center;padding:7px;background:rgba(105,213,208,.12);border-color:rgba(105,213,208,.2);font-size:11px}
.footer{margin:12px 2px 0;display:flex;justify-content:space-between;font-size:10px;color:var(--muted)}.status{color:var(--accent)}
</style><body><main class="shell">
<header class="head"><div class="logo">EL</div><div><h1>MR_SIAVASH_EL_AI</h1><div class="sub muted">مرکز هوشمند ابزارها و خدمات تلگرام</div></div><div class="pill">BOT API 10.5</div></header>
<section class="welcome"><strong>داشبورد تعاملی شما</strong><p>پروفایل، آمار، ابزارها و تنظیمات را بدون خروج از همین پیام مدیریت کن.</p></section>
<section class="grid">
<button data-action="profile"><b><span class="ico">👤</span>پروفایل من</b><span>مشخصات حساب و اطلاعات شخصی</span></button>
<button data-action="stats"><b><span class="ico">▥</span>گزارش فعالیت</b><span>آمار گفت‌وگو و روند استفاده</span></button>
<button data-action="tools"><b><span class="ico">✦</span>مرکز ابزارها</b><span>جست‌وجو، استیکر، گروه و رسانه</span></button>
<button data-action="privacy"><b><span class="ico">◈</span>حریم خصوصی</b><span>مدیریت تاریخچه و داده‌های خودت</span></button>
<button data-action="telegram"><b><span class="ico">⌘</span>قابلیت‌های تلگرام</b><span>Rich Messages، Widget و Inline</span></button>
<button data-action="help"><b><span class="ico">?</span>راهنما و پشتیبانی</b><span>روش استفاده و فهرست فرمان‌ها</span></button>
</section>
<section class="viewer">
<div class="caption">تنظیمات شخصی همین پیام</div>
<div class="viewerGrid"><button id="viewerLike" type="button">♡ پسندیدن</button><button id="viewerBookmark" type="button">☆ ذخیره</button></div>
<div class="viewerState" id="viewerState">وضعیت شخصی هنوز تنظیم نشده است.</div>
</section>
<section class="result" id="result" aria-live="polite"><h2 id="title">اطلاعات</h2><div id="body"></div></section>
<div class="actions"><button id="refresh">↻ بروزرسانی</button><button id="hide">بستن جزئیات</button></div>
<footer class="footer"><span>طراحی فارسی · راست‌چین · تعاملی</span><span class="status" id="status">آماده</span></footer>
</main><script>
(function(){
"use strict";
var result=document.getElementById("result"),title=document.getElementById("title"),body=document.getElementById("body"),status=document.getElementById("status");
var viewerState=document.getElementById("viewerState"),viewerLike=document.getElementById("viewerLike"),viewerBookmark=document.getElementById("viewerBookmark");
function renderChatData(){
 var value={};try{value=JSON.parse(TelegramWidget.chatData||"{}");}catch(_){}
 var liked=value&&value.liked===true,bookmarked=value&&value.bookmarked===true;
 viewerLike.textContent=liked?"♥ پسندیده شد":"♡ پسندیدن";
 viewerBookmark.textContent=bookmarked?"★ ذخیره شد":"☆ ذخیره";
 viewerState.textContent="نسخهٔ داده: "+String(Number.isSafeInteger(value&&value.revision)?value.revision:"—");
}
function changeViewerState(action){
 status.textContent="در حال ذخیره…";
 TelegramWidget.request(action).then(function(answer){
  try{var value=JSON.parse(answer.result||"{}");show(value);status.textContent="ذخیره شد";}
  catch(_){status.textContent="پاسخ معتبر نبود";}
 },function(){status.textContent="ذخیره انجام نشد";});
}
function show(data){
 if(!data||typeof data!=="object")return;
 title.textContent=String(data.title||"اطلاعات");
 body.replaceChildren();
 (Array.isArray(data.lines)?data.lines:[]).slice(0,12).forEach(function(line){
  var p=document.createElement("p");p.textContent=String(line);body.appendChild(p);
 });
 result.classList.add("show");status.textContent="بروزرسانی شد";
}
function ask(action){
 status.textContent="در حال دریافت…";
 TelegramWidget.request(action).then(function(answer){
  try{show(JSON.parse(answer.result||"{}"));}
  catch(_){status.textContent="پاسخ معتبر نبود";}
 },function(){status.textContent="ارتباط برقرار نشد";});
}
Array.prototype.forEach.call(document.querySelectorAll("[data-action]"),function(button){
 button.addEventListener("click",function(){ask(button.getAttribute("data-action"));});
});
document.getElementById("refresh").addEventListener("click",function(){ask("stats");});
document.getElementById("hide").addEventListener("click",function(){result.classList.remove("show");status.textContent="آماده";});
viewerLike.addEventListener("click",function(){changeViewerState("viewer:like");});
viewerBookmark.addEventListener("click",function(){changeViewerState("viewer:bookmark");});
if(typeof TelegramWidget!=="undefined"&&typeof TelegramWidget.onEvent==="function"){
 TelegramWidget.onEvent("themeChanged",function(){status.textContent="پوسته بروزرسانی شد";});
 TelegramWidget.onEvent("chatDataChanged",renderChatData);
}
if(typeof TelegramWidget!=="undefined"){renderChatData();if(typeof TelegramWidget.ready==="function")TelegramWidget.ready();}
})();
</script></body></html>`;
}

export function buildSharedDashboardWidgetHtml() {
  // Shared widgets expose publicData to every forward; never embed account data here.
  return String.raw`<!doctype html><html lang="fa" dir="rtl"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><style>
:root{color-scheme:dark;--bg:var(--tg-theme-bg-color,#111820);--card:var(--tg-theme-secondary-bg-color,#1b2630);--text:var(--tg-theme-text-color,#f3f6fa);--muted:var(--tg-theme-hint-color,#9ba9b7);--accent:#69d5d0;--line:rgba(255,255,255,.1)}
*{box-sizing:border-box}body{margin:0;padding:12px;background:radial-gradient(ellipse at 12% 0%,rgba(54,159,153,.2),transparent 44%),var(--bg);color:var(--text);font:14px/1.7 system-ui,sans-serif}
main{border:1px solid var(--line);border-radius:22px;padding:16px;background:linear-gradient(145deg,rgba(40,58,66,.96),rgba(22,31,40,.96));box-shadow:0 12px 32px rgba(0,0,0,.24)}
header{display:flex;align-items:center;gap:12px}.logo{width:44px;height:44px;border-radius:14px;display:grid;place-items:center;background:linear-gradient(135deg,#62d4c8,#398b9c 55%,#477fc2);color:#07191d;font-size:20px;font-weight:900}h1{font-size:16px;margin:0}small,.muted{color:var(--muted)}
.card{margin-top:16px;padding:14px;border:1px solid rgba(105,213,208,.2);border-radius:16px;background:rgba(105,213,208,.07)}.caption{font-size:11px;color:var(--muted)}.message{font-size:15px;font-weight:750;margin:7px 0;white-space:pre-wrap;overflow-wrap:anywhere}
button{width:100%;margin-top:12px;padding:11px;border:1px solid rgba(105,213,208,.24);border-radius:13px;background:rgba(105,213,208,.12);color:var(--text);font:inherit;font-weight:700}
.status{margin-top:10px;font-size:11px;color:var(--muted);display:flex;justify-content:space-between}
</style><body><main><header><div class="logo">EL</div><div><h1>MR_SIAVASH_EL_AI</h1><small>ویجت اشتراکی و همگام‌شونده</small></div></header>
<section class="card"><div class="caption">اطلاعیهٔ عمومی · برای همهٔ نسخه‌ها یکسان</div><div class="message" id="message">در حال دریافت دادهٔ عمومی…</div><div class="caption" id="revision">نسخهٔ داده: —</div></section>
<button id="refresh" type="button">↻ دریافت آخرین وضعیت</button><div class="status"><span>حالت اشتراکی</span><span id="status">آماده</span></div>
</main><script>
(function(){
"use strict";
var message=document.getElementById("message"),revision=document.getElementById("revision"),status=document.getElementById("status");
function render(raw){
 var value=raw;
 if(typeof raw==="string"){try{value=JSON.parse(raw);}catch(_){value={message:raw};}}
 if(!value||typeof value!=="object"||Array.isArray(value))value={};
 message.textContent=typeof value.message==="string"?value.message:"وضعیت عمومی ثبت نشده است.";
 revision.textContent="نسخهٔ داده: "+String(Number.isSafeInteger(value.revision)?value.revision:"—");
}
function read(){try{render(TelegramWidget.publicData||"{}");}catch(_){render("{}");}}
function refresh(){
 status.textContent="در حال دریافت…";
 TelegramWidget.request("refresh").then(function(answer){
  try{var value=JSON.parse(answer.result||"{}");render(value.public_data||"{}");status.textContent="بروزرسانی شد";}
  catch(_){status.textContent="پاسخ معتبر نبود";}
 },function(error){status.textContent=error&&error.name==="WidgetRequestError"?"درخواست پذیرفته نشد":"ارتباط برقرار نشد";});
}
document.getElementById("refresh").addEventListener("click",refresh);
if(typeof TelegramWidget!=="undefined"){
 if(typeof TelegramWidget.watchPublicData==="function")TelegramWidget.watchPublicData();
 if(typeof TelegramWidget.onEvent==="function")TelegramWidget.onEvent("publicDataChanged",read);
 if(typeof TelegramWidget.ready==="function")TelegramWidget.ready();
}
read();
})();
</script></body></html>`;
}

export function buildDashboardFallbackHtml() {
  return [
    "<h1>✨ MR_SIAVASH_EL_AI</h1>",
    "<p>مرکز ابزارها · خدمات هوشمند تلگرام</p>",
    "<hr/>",
    "<h2>👤 حساب کاربری</h2>",
    "<p>/me — پروفایل شخصی</p><p>/stats — گزارش فعالیت</p>",
    "<h2>🔎 ابزارها</h2>",
    "<p>/search — جست‌وجوی آرشیو شخصی</p><p>/gpinfo — گزارش گروه</p><p>/uchk — اطلاعات عمومی گروه</p><p>/number — بررسی قالب شماره</p><p>/sticker — اطلاعات استیکر</p>",
    "<h2>🔐 حریم خصوصی</h2>",
    "<p>/history on — فعال‌سازی اختیاری تاریخچه</p><p>/history off — خاموش‌سازی و پاک‌سازی تاریخچه</p>",
    "<details><summary>قابلیت‌های تعاملی جدید</summary><p>گزارش‌های Rich، جدول‌ها، جزئیات بازشونده و داشبورد تعاملی داخل پیام.</p></details>",
    "<footer>نسخهٔ جدید رابط تلگرام · MR_SIAVASH_EL_AI</footer>",
    buildRichNavigationButtons(),
  ].join("");
}

export function buildProfileRichHtml(profile, stats, historyEnabled) {
  const name = escapeTelegramRichHtml([profile?.firstName, profile?.lastName].filter(Boolean).join(" ") || "ثبت نشده");
  const username = profile?.username ? "@" + escapeTelegramRichHtml(profile.username) : "تنظیم نشده";
  const userId = escapeTelegramRichHtml(profile?.id ?? "نامشخص");
  const language = escapeTelegramRichHtml(profile?.languageCode || "ارسال نشده");
  const count = safeNumber(stats?.total_messages);
  const userMessages = safeNumber(stats?.user_messages);
  const aiMessages = safeNumber(stats?.assistant_messages);
  const archiveRows = stats
    ? "<table bordered striped><tr><td>پیام‌های ثبت‌شده شما:</td><td>" + userMessages + "</td></tr><tr><td>پاسخ‌های ثبت‌شده EL_AI:</td><td>" + aiMessages + "</td></tr><tr><td>مجموع رکوردها:</td><td>" + count + "</td></tr></table>"
    : "<p>آرشیو این حساب هنوز فعال نشده است. برای فعال‌سازی اختیاری و جست‌وجوی پیام‌های بعدی، /history on را بفرست.</p>";
  const first = stats?.first_message_at ? escapeTelegramRichHtml(formatRichDate(stats.first_message_at)) : "ثبت نشده";
  const last = stats?.last_message_at ? escapeTelegramRichHtml(formatRichDate(stats.last_message_at)) : "ثبت نشده";
  return [
    "<h1>👤 پروفایل کاربری</h1>",
    "<p><b>" + name + "</b> · " + username + "</p>",
    "<table bordered striped><tr><td>شناسه عددی خودت:</td><td><code>" + userId + "</code></td></tr><tr><td>زبان تلگرام:</td><td>" + language + "</td></tr><tr><td>تاریخ ساخت حساب:</td><td>از Bot API قابل دریافت نیست</td></tr></table>",
    "<h2>📊 آمار فعالیت در EL_AI</h2>",
    archiveRows,
    "<details><summary>جزئیات زمان‌بندی</summary><p>اولین رکورد: " + first + "</p><p>آخرین رکورد: " + last + "</p></details>",
    "<blockquote>این گزارش فقط پیام‌های گفت‌وگوی همین حساب با EL_AI را پوشش می‌دهد؛ نه پیام‌های کل تلگرام یا گروه‌ها.</blockquote>",
    "<footer>وضعیت تاریخچه: " + (historyEnabled ? "فعال" : "خاموش") + "</footer>",
    buildRichNavigationButtons(),
  ].join("");
}

export function buildStatsRichHtml(stats, historyEnabled = true) {
  const total = safeNumber(stats?.total_messages);
  const user = safeNumber(stats?.user_messages);
  const assistant = safeNumber(stats?.assistant_messages);
  const first = stats?.first_message_at ? escapeTelegramRichHtml(formatRichDate(stats.first_message_at)) : "ثبت نشده";
  const last = stats?.last_message_at ? escapeTelegramRichHtml(formatRichDate(stats.last_message_at)) : "ثبت نشده";
  return [
    "<h1>▥ گزارش فعالیت</h1>",
    "<p>آمار گفت‌وگوی شخصی شما با MR_SIAVASH_EL_AI</p>",
    "<table bordered striped><tr><td>مجموع پیام‌ها</td><td><b>" + total + "</b></td></tr><tr><td>پیام‌های شما</td><td>" + user + "</td></tr><tr><td>پاسخ‌های دستیار</td><td>" + assistant + "</td></tr></table>",
    "<details><summary>بازه زمانی فعالیت</summary><p>اولین پیام: " + first + "</p><p>آخرین پیام: " + last + "</p></details>",
    "<footer>تاریخچه: " + (historyEnabled ? "فعال" : "خاموش") + " · داده‌ها فقط متعلق به حساب فعلی هستند.</footer>",
    buildRichNavigationButtons(),
  ].join("");
}

export function buildSearchRichHtml(query, matches) {
  const rows = (Array.isArray(matches) ? matches : []).slice(0, 6);
  const body = rows.length
    ? rows.map((item, index) => "<details><summary>نتیجه " + (index + 1) + " · " + escapeTelegramRichHtml(item.role === "user" ? "پیام شما" : "پاسخ EL_AI") + "</summary><p>" + escapeTelegramRichHtml(item.excerpt) + "</p><footer>" + escapeTelegramRichHtml(item.timestamp) + "</footer></details>").join("")
    : "<p>در پیام‌های آرشیو شخصی موردی پیدا نشد.</p>";
  return "<h1>⌕ نتایج جست‌وجو</h1><p>عبارت جست‌وجو: <b>" + escapeTelegramRichHtml(query) + "</b></p>" + body + "<footer>فقط آرشیو خصوصی همین حساب جست‌وجو شده است.</footer>" + buildRichNavigationButtons();
}

export function buildGroupRichHtml(chat, memberCount, adminCount) {
  const rawUsername = typeof chat?.username === "string" ? chat.username.replace(/^@/, "") : "";
  const username = rawUsername ? "@" + escapeTelegramRichHtml(rawUsername) : "عمومی نیست";
  return [
    "<h1>▦ گزارش گروه یا کانال</h1>",
    "<p><b>" + escapeTelegramRichHtml(chat?.title || "بدون عنوان") + "</b></p>",
    "<table bordered striped><tr><td>نوع</td><td>" + escapeTelegramRichHtml(chat?.type || "نامشخص") + "</td></tr><tr><td>نام کاربری</td><td>" + username + "</td></tr><tr><td>شناسه</td><td><code>" + escapeTelegramRichHtml(chat?.id ?? "نامشخص") + "</code></td></tr><tr><td>تعداد اعضا:</td><td>" + safeNumber(memberCount) + "</td></tr><tr><td>تعداد مدیران:</td><td>" + safeNumber(adminCount) + "</td></tr></table>",
    chat?.description ? "<details><summary>توضیحات</summary><p>" + escapeTelegramRichHtml(chat.description) + "</p></details>" : "",
    "<footer>فقط اطلاعات عمومی فعلی گروه/کانال نشان داده می‌شود. حساب‌های شخصی و تاریخچه نام‌های قبلی افراد جست‌وجو نمی‌شوند؛ فهرست اعضا یا اطلاعات خصوصی آن‌ها نمایش داده نمی‌شود.</footer>",
    buildRichNavigationButtons(),
  ].join("");
}

export function buildStickerRichHtml(sticker, stickerSet) {
  return [
    "<h1>✦ مشخصات استیکر</h1>",
    "<table bordered striped><tr><td>ایموجی</td><td>" + escapeTelegramRichHtml(sticker?.emoji || "ثبت نشده") + "</td></tr><tr><td>ابعاد</td><td>" + (sticker?.width && sticker?.height ? safeNumber(sticker.width) + " × " + safeNumber(sticker.height) : "نامشخص") + "</td></tr><tr><td>قالب</td><td>" + (sticker?.isVideo ? "ویدئویی" : sticker?.isAnimated ? "متحرک" : "ثابت") + "</td></tr><tr><td>بسته</td><td>" + escapeTelegramRichHtml(sticker?.setName || "بدون بسته") + "</td></tr></table>",
    stickerSet ? "<details><summary>جزئیات بسته</summary><p>عنوان: " + escapeTelegramRichHtml(stickerSet.title || "ثبت نشده") + "</p><p>تعداد استیکرهای بسته: " + safeNumber(stickerSet.count) + "</p></details>" : "",
    "<footer>شناسه فایل و اطلاعات سازنده نمایش داده نمی‌شود.</footer>",
    buildRichNavigationButtons(),
  ].join("");
}

export function buildAssistantRichHtml(answer) {
  const normalized = String(answer ?? "").slice(0, 3500);
  return "<p>" + escapeTelegramRichHtml(normalized).replace(/\r\n|\r|\n/g, "<br/>") + "</p>";
}

function formatRichDate(value) {
  const seconds = Number(value);
  if (!Number.isFinite(seconds) || seconds <= 0) return "ثبت نشده";
  return new Date(seconds * 1000).toISOString().replace("T", " ").replace(".000Z", " UTC").replace("Z", " UTC");
}
