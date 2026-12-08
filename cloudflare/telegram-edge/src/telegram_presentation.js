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

export function buildDashboardWidgetHtml(isOwner = false) {
  const ownerPanel = isOwner
    ? '<section class="owner"><div class="section-title"><span>⚙️</span><div><b>فضای اختصاصی مالک</b><small>میانبرهای خصوصی مدیریت دستیار</small></div></div><div class="chips"><span>/task</span><span>/tasks</span><span>/memory</span><span>/remind</span><span>/session</span><span>/model</span><span>/persona</span><span>/intent</span><span>/biz</span><span>/bizassist</span><span>/bizquick</span></div><button class="owner-action" data-action="owner">بازکردن راهنمای فرمان‌های مالک <span>←</span></button></section>'
    : "";
  return [
    '<!doctype html><html lang="fa" dir="rtl"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><style>',
    ':root{color-scheme:dark;--bg:var(--tg-theme-bg-color,#0c121b);--text:var(--tg-theme-text-color,#f3f6fb);--muted:var(--tg-theme-hint-color,#9ba9b7);--line:rgba(255,255,255,.1);--a:#65d5ca;--b:#80a9ff;--c:#b69bff}',
    '*{box-sizing:border-box}body{margin:0;padding:13px;background:radial-gradient(ellipse at 8% 0%,rgba(73,190,183,.2),transparent 40%),radial-gradient(ellipse at 95% 8%,rgba(95,125,220,.2),transparent 43%),var(--bg);color:var(--text);font:14px/1.65 system-ui,-apple-system,"Segoe UI",sans-serif}',
    '.shell{max-width:760px;margin:auto;border:1px solid rgba(176,207,229,.16);border-radius:26px;padding:16px;background:linear-gradient(150deg,rgba(30,48,66,.98),rgba(13,22,35,.99) 58%,rgba(24,28,49,.98));box-shadow:0 18px 48px rgba(0,0,0,.34),inset 0 1px rgba(255,255,255,.07)}',
    '.head{display:flex;align-items:center;gap:12px;position:relative}.logo{width:54px;height:54px;display:grid;place-items:center;flex:none;border-radius:19px;background:linear-gradient(145deg,#a4f3e5 0%,#70c8d8 42%,#819cf0 75%,#b49af5 100%);color:#101d2b;font-size:20px;font-weight:950;box-shadow:0 9px 28px rgba(85,185,194,.3),inset 0 1px rgba(255,255,255,.7);border:1px solid rgba(255,255,255,.35)}',
    'h1{font-size:17px;line-height:1.35;margin:0;font-weight:900}.sub{color:var(--muted);font-size:10px;margin-top:3px}.version{margin-inline-start:auto;border:1px solid rgba(112,210,207,.32);color:var(--a);border-radius:999px;padding:4px 8px;font-size:9px;white-space:nowrap}',
    '.hero{margin:16px 0 13px;padding:16px 14px;border:1px solid rgba(139,209,221,.24);border-radius:21px;background:linear-gradient(115deg,rgba(65,174,166,.2),rgba(69,104,165,.16) 58%,rgba(119,96,176,.15));box-shadow:inset 0 1px rgba(255,255,255,.08)}.hero b{font-size:17px}.hero p{margin:5px 0 0;color:#c0ccda;font-size:11px}',
    '.quick{display:flex;flex-wrap:wrap;gap:7px;margin-top:12px}.quick span{font-size:10px;border:1px solid rgba(255,255,255,.13);border-radius:999px;padding:5px 10px;color:#e0eaf4;background:rgba(7,17,29,.28);box-shadow:inset 0 1px rgba(255,255,255,.05)}',
    '.section-title{display:flex;align-items:center;gap:10px;margin:18px 2px 10px}.section-title>span{width:36px;height:36px;display:grid;place-items:center;border-radius:13px;font-size:19px;background:linear-gradient(145deg,rgba(108,210,202,.17),rgba(120,151,226,.13));border:1px solid rgba(148,205,220,.15)}.section-title b{display:block;font-size:13px;font-weight:850}.section-title small{display:block;color:var(--muted);font-size:10px;margin-top:2px}',
    '.grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:10px}.tile{min-height:104px;border:1px solid rgba(188,211,230,.16);border-radius:18px;padding:12px;text-align:right;background:linear-gradient(145deg,rgba(255,255,255,.075),rgba(255,255,255,.018));color:var(--text);font:inherit;transition:transform .16s,border-color .16s;box-shadow:inset 0 1px rgba(255,255,255,.045)}.tile:active{transform:scale(.985);border-color:rgba(117,220,211,.55)}.tile b{display:block;font-size:13px;font-weight:850;position:relative}.tile .ico{display:inline-grid;place-items:center;width:34px;height:34px;margin-left:6px;border-radius:12px;font-size:20px;vertical-align:middle;background:rgba(125,170,205,.12);border:1px solid rgba(255,255,255,.08)}.tile small{display:block;color:#aab9c9;font-size:10px;line-height:1.65;margin-top:8px;padding-right:2px;position:relative}',
    '.owner{margin-top:14px;border:1px solid rgba(182,155,255,.28);border-radius:19px;padding:12px;background:linear-gradient(115deg,rgba(128,105,203,.16),rgba(64,123,160,.1));box-shadow:inset 0 1px rgba(255,255,255,.06)}.owner .section-title{margin:0 0 10px}.chips{display:flex;flex-wrap:wrap;gap:7px}.chips span{border:1px solid rgba(182,155,255,.28);border-radius:10px;padding:5px 9px;color:#e0d8ff;font-size:10px;background:rgba(12,13,31,.34)}.owner-action{width:100%;margin-top:11px;border:1px solid rgba(182,155,255,.34);border-radius:13px;padding:10px 12px;background:linear-gradient(100deg,rgba(174,151,248,.18),rgba(101,167,202,.1));color:var(--text);font:inherit;font-size:11px;text-align:right}.owner-action span{float:left;color:var(--c)}',
    '.result{display:none;margin-top:12px;padding:12px;border:1px solid rgba(128,169,255,.28);background:rgba(48,85,119,.18);border-radius:15px;overflow-wrap:anywhere}.result.show{display:block}.result h2{font-size:13px;margin:0 0 7px}.result p{margin:5px 0;font-size:11px}.actions{display:flex;gap:8px;margin-top:10px}.actions button{min-height:36px;flex:1;text-align:center;padding:6px;background:rgba(101,213,202,.1);border:1px solid rgba(101,213,202,.22);color:var(--text);border-radius:11px;font:inherit;font-size:10px}',
    '.foot{margin:14px 2px 1px;padding-top:10px;border-top:1px solid rgba(255,255,255,.08);display:flex;justify-content:space-between;gap:8px;color:var(--muted);font-size:9px}.state{color:#8be2d5}.tile:focus-visible,button:focus-visible{outline:2px solid #8be2d5;outline-offset:3px}@media(min-width:560px){.grid{grid-template-columns:repeat(3,minmax(0,1fr))}.shell{padding:19px}.hero{padding:19px}}@media(prefers-reduced-motion:reduce){*{transition:none!important}}',
    '</style><body><main class="shell">',
    '<header class="head"><div class="logo">EL✦</div><div><h1>MR_SIAVASH_EL_AI</h1><div class="sub">✨ دستیار شخصی · مرکز فرمان هوشمند ✨</div></div><span class="version">🚀 BOT API 10.5</span></header>',
    '<section class="hero"><b>✨ خوش آمدی به فضای هوشمندت!</b><p>یک تجربه یکپارچه برای گفت‌وگو، مدیریت کارها، دسترسی به ابزارها و کنترل داده‌های شخصی. هر بخش را انتخاب کن تا جزئیاتش را ببینی.</p><div class="quick"><span>🤖 AI Assistant</span><span>🛡️ Privacy First</span><span>⚡ Smart Tools</span><span>💎 Interactive UI</span></div></section>',
    '<div class="section-title"><span>🧭</span><div><b>دنیای امکانات</b><small>هر کارت یک مسیر مستقل است؛ لمس کن و وارد جزئیات شو</small></div></div>',
    '<section class="grid">',
    '<button class="tile" data-action="profile"><b><span class="ico">🪪</span> پروفایل من</b><small>نمایه حساب، شناسه و اطلاعات قابل مشاهده</small></button>',
    '<button class="tile" data-action="stats"><b><span class="ico">📈</span> آمار و گزارش‌ها</b><small>نمای کلی فعالیت و آمار گفت‌وگوی همین حساب</small></button>',
    '<button class="tile" data-action="tools"><b><span class="ico">🧰</span> جعبه‌ابزار هوشمند</b><small>ابزارهای تلگرام، متن، محاسبه و قابلیت‌های مجاز</small></button>',
    '<button class="tile" data-action="privacy"><b><span class="ico">🛡️</span> حریم خصوصی</b><small>مدیریت آرشیو، نگهداری و داده‌های شخصی</small></button>',
    '<button class="tile" data-action="telegram"><b><span class="ico">💬</span> تجربه تلگرام</b><small>منوهای تعاملی، پیام‌های غنی و ابزارهای Inline</small></button>',
    '<button class="tile" data-action="help"><b><span class="ico">🧭</span> راهنمای هوشمند</b><small>آموزش قدم‌به‌قدم فرمان‌ها همراه با مثال کاربردی</small></button>',
    ...(isOwner ? ['<button class="tile" data-action="business"><b><span class="ico">🏢</span> دستیار Business</b><small>پیشنهاد پاسخ فارسی، پاسخ‌های آماده و کنترل حساب متصل</small></button>'] : []),
    '</section>',
    ownerPanel,
    '<section class="result" id="result" aria-live="polite"><h2 id="title">اطلاعات</h2><div id="body"></div></section>',
    '<div class="actions"><button id="refresh">↻ بروزرسانی آمار</button><button id="hide">بستن جزئیات</button></div>',
    '<footer class="foot"><span>طراحی فارسی · راست‌چین · تعاملی</span><span class="state" id="status">آماده</span></footer>',
    '</main><script>(function(){',
    '"use strict";var result=document.getElementById("result"),title=document.getElementById("title"),body=document.getElementById("body"),status=document.getElementById("status");',
    'function show(data){if(!data||typeof data!=="object")return;title.textContent=String(data.title||"اطلاعات");body.replaceChildren();(Array.isArray(data.lines)?data.lines:[]).slice(0,12).forEach(function(line){var p=document.createElement("p");p.textContent=String(line);body.appendChild(p);});result.classList.add("show");status.textContent="بروزرسانی شد";}',
    'function ask(action){if(typeof TelegramWidget==="undefined"||typeof TelegramWidget.request!=="function"){status.textContent="این نسخه از Widget پشتیبانی نمی‌کند";return;}status.textContent="در حال دریافت…";TelegramWidget.request(action).then(function(answer){try{show(JSON.parse(answer.result||"{}"));}catch(_){status.textContent="پاسخ معتبر نبود";}},function(){status.textContent="ارتباط برقرار نشد";});}',
    'Array.prototype.forEach.call(document.querySelectorAll("[data-action]"),function(button){button.addEventListener("click",function(){ask(button.getAttribute("data-action"));});});',
    'document.getElementById("refresh").addEventListener("click",function(){ask("stats");});document.getElementById("hide").addEventListener("click",function(){result.classList.remove("show");status.textContent="آماده";});',
    'if(typeof TelegramWidget!=="undefined"&&typeof TelegramWidget.onEvent==="function")TelegramWidget.onEvent("themeChanged",function(){status.textContent="پوسته بروزرسانی شد";});if(typeof TelegramWidget!=="undefined"&&typeof TelegramWidget.ready==="function")TelegramWidget.ready();',
    '})();</script></body></html>',
  ].join("");
}
export function buildDashboardFallbackHtml(isOwner = false) {
  const sections = [
    "<h1>✨ MR_SIAVASH_EL_AI</h1>",
    "<blockquote>🚀 مرکز فرمان هوشمند · دستیار شخصی تو در تلگرام</blockquote>",
    "<p>برای شروع یک بخش را انتخاب کن یا فرمان موردنظرت را از منوی پایین صفحه چت اجرا کن.</p>",
    "<h2>👤 حساب و گزارش‌ها</h2>",
    "<p><code>/me</code> و <code>/user</code> — پروفایل حساب فعلی</p><p><code>/stats</code> — گزارش فعالیت گفت‌وگوی خودت</p>",
    "<h2>🧰 ابزارهای عمومی</h2>",
    "<p><code>/search</code> — جست‌وجو در آرشیو شخصیِ فعال‌شده</p><p><code>/gpinfo</code> — آمار گروه با مجوز مدیریتی</p><p><code>/uchk</code> و <code>/namechk</code> — اطلاعات عمومی گروه یا کانال</p><p><code>/number</code> — بررسی قالب بین‌المللی شماره</p><p><code>/sticker</code> — مشخصات استیکر ارسالی</p>",
    "<h2>🔐 کنترل حریم خصوصی</h2>",
    "<p><code>/history on</code> — فعال‌کردن اختیاری آرشیو</p><p><code>/history off</code> — خاموش‌کردن و حذف آرشیو</p><p><code>/history clear</code> — پاک‌کردن آرشیو بدون تغییر تنظیم</p>",
    "<h2>💬 گفت‌وگو و وضعیت</h2>",
    "<p>پیام عادی — گفت‌وگو با دستیار هوشمند</p><p><code>/stop</code> — توقف پاسخ در حال تولید</p><p><code>/status</code> — بررسی وضعیت سرویس</p><p><code>/guide</code> — راهنمای شروع و استفاده</p>",
  ];
  if (isOwner) {
    sections.push(
      "<h2>⚙️ فضای اختصاصی مالک</h2>",
      "<h2>🏢 دستیار Telegram Business</h2>",
      "<p><code>/biz</code> — پنل کنترل Business</p><p><code>/bizassist on|off</code> — پیشنهاد سه پاسخ فارسی با انتخاب دستی قبل از ارسال</p><p><code>/bizquick add KEY | TEXT</code> و <code>/bizquick del KEY</code> — مدیریت حداکثر ۲۰ پاسخ آماده</p><p><code>/bizreadmode on|off</code> — خواندن خودکار پیام‌های جدید با مجوز read</p><p><code>/bizstatus</code> — وضعیت اتصال و مجوزهای زنده</p><p>روی پیام مشتری Reply کن: <code>/bizsuggest</code> برای پیش‌نویس هوشمند، <code>/bizquick KEY</code> برای پاسخ آماده، <code>/bizread</code> برای خوانده‌شدن یا <code>/bizsticker</code> برای بازفرستادن استیکر موجود.</p>",
      "<p><code>/task</code>، <code>/tasks</code> و <code>/done ID</code> — مدیریت وظایف</p><p><code>/memory</code>، <code>/memories</code> و <code>/forget ID</code> — یادداشت‌های رمزگذاری‌شده</p><p><code>/remind</code>، <code>/reminders</code> و <code>/cancelremind ID</code> — یادآوری‌ها</p>",
      "<p><code>/model</code> و <code>/session</code> — مدل و نشست گفت‌وگو</p><p><code>/persona</code> — سبک پاسخ‌گویی خصوصی مالک (balanced، concise، technical)</p><p><code>/intent</code> — تحلیل هدف و پیش‌نمایش، بدون اجرا</p>",
      "<p><code>/translate</code>، <code>/summarize</code> و <code>/research</code> — ابزارهای متن و پژوهش</p><p><code>/tools_local</code>، <code>/calc</code>، <code>/textstats</code> و <code>/jsoncheck</code> — ابزارهای مجاز</p><p><code>/poll</code> و <code>/quiz</code> — نظرسنجی و آزمون خصوصی</p>",
      "<blockquote>🔒 این فرمان‌ها فقط در گفت‌وگوی خصوصی مالک قابل استفاده‌اند.</blockquote>",
    );
  }
  sections.push(
    "<h2>✨ تجربه تعاملی</h2>",
    "<p>داشبورد Widget، پیام‌های Rich، جدول‌ها، جزئیات بازشونده، پاسخ‌های جریانی و Inline Mode در محدوده پشتیبانی‌شده.</p>",
    "<footer>📚 راهنمای کامل: <code>/help</code> · MR_SIAVASH_EL_AI</footer>",
  );
  return sections.join("");
}
export function buildGuideRichHtml(page = "start", isOwner = false) {
  const aliases = { general: "public", account: "public", security: "privacy", owner: "ai", tasks: "work", productivity: "work" };
  let selected = typeof page === "string" ? page.trim().toLowerCase() : "start";
  selected = aliases[selected] || selected;
  if (!["start", "public", "privacy", "ai", "work", "tools", "business"].includes(selected)) selected = "start";
  if (!isOwner && ["ai", "work", "tools", "business"].includes(selected)) selected = "public";
  const content = {
    start: [
      "<p>این راهنما برای استفاده سریع و درست از ربات نوشته شده است. هر فرمان با علامت <code>/</code> شروع می‌شود.</p>",
      "<h2>🚀 شروع در سه قدم</h2>",
      "<table bordered striped><tr><td>۱</td><td><code>/start</code> یا <code>/menu</code></td><td>بازکردن داشبورد</td></tr><tr><td>۲</td><td>یک فرمان از منوی تلگرام انتخاب کن</td><td>دیدن توضیح و قالب ورودی</td></tr><tr><td>۳</td><td>نمونه را با متن خودت جایگزین کن</td><td>ارسال فرمان</td></tr></table>",
      "<h2>🧭 صفحه‌های راهنما</h2>",
      "<p><code>/help public</code> — فرمان‌های عمومی</p><p><code>/help privacy</code> — حریم خصوصی</p>",
      isOwner ? "<p><code>/help ai</code> — دستیار و هوش مصنوعی</p><p><code>/help work</code> — وظایف، حافظه و یادآوری</p><p><code>/help tools</code> — ابزارهای محاسباتی و نظرسنجی</p><p><code>/help business</code> — دستیار Telegram Business</p>" : "",
      "<h2>🔐 دو سطح دسترسی</h2>",
      "<p>ابزارهای عمومی فقط اطلاعات خودِ فرستنده یا اطلاعات فعلی و عمومی گروه را نشان می‌دهند. فرمان‌های مدیریتی مالک فقط در گفت‌وگوی خصوصی مالک فعال‌اند.</p>",
      "<blockquote>نمایش یک فرمان در رابط کاربری جایگزین کنترل دسترسی سمت سرور نیست؛ هر فرمان حساس در خود Worker نیز بررسی می‌شود.</blockquote>",
    ],
    public: [
      "<h2>🏠 شروع و حساب کاربری</h2>",
      "<details><summary><code>/start</code> و <code>/menu</code> — داشبورد</summary><p>داشبورد تعاملی و میانبرهای اصلی را باز می‌کنند. در صورت ناسازگاری نسخه تلگرام، پیام Rich یا منوی جایگزین نشان داده می‌شود.</p></details>",
      "<details><summary><code>/me</code> و <code>/user</code> — پروفایل</summary><p>اطلاعات قابل مشاهده حساب فعلی مانند نام، نام کاربری، شناسه عددی و زبان را نمایش می‌دهند. تاریخ ساخت حساب از Bot API در دسترس نیست.</p></details>",
      "<details><summary><code>/stats</code> — گزارش فعالیت</summary><p>آمار گفت‌وگوی همین حساب با ربات را نشان می‌دهد. برای کاربران عمومی، آرشیو باید قبلاً با رضایت خودشان فعال شده باشد.</p></details>",
      "<h2>🔎 اطلاعات گروه و ابزارها</h2>",
      "<details><summary><code>/gpinfo @group</code> — گزارش آماری گروه</summary><p>اطلاعات تجمیعی مانند تعداد اعضا و مدیران را نمایش می‌دهد. هم ربات و هم درخواست‌دهنده باید در همان گروه/کانال مدیر باشند.</p></details>",
      "<details><summary><code>/uchk @group</code> و <code>/namechk @group</code> — اطلاعات عمومی</summary><p>عنوان، نوع و اطلاعات عمومی فعلی گروه یا کانال را بررسی می‌کنند. تاریخچه نام‌های قبلی افراد یا شناسه‌های خصوصی جست‌وجو نمی‌شوند.</p></details>",
      "<details><summary><code>/number +4915112345678</code> — بررسی قالب شماره</summary><p>فقط ساختار بین‌المللی E.164 را اعتبارسنجی می‌کند؛ مالک، هویت، موقعیت یا فعال‌بودن شماره را شناسایی نمی‌کند.</p></details>",
      "<details><summary><code>/sticker</code> — مشخصات استیکر</summary><p>یک استیکر را مستقیماً برای ربات بفرست. مشخصات ایمن و اطلاعات عمومی بسته نمایش داده می‌شود؛ شناسه فایل و اطلاعات سازنده افشا نمی‌شوند.</p></details>",
      "<h2>💬 گفت‌وگو و وضعیت</h2>",
      "<p>یک پیام عادی بفرست تا با دستیار گفت‌وگو کنی.</p><p><code>/stop</code> درخواست توقف پاسخ در حال تولید را ثبت می‌کند. <code>/status</code> وضعیت کلی آماده‌بودن سرویس را نمایش می‌دهد.</p>",
    ],
    privacy: [
      "<h2>🔐 وضعیت پیش‌فرض</h2>",
      "<p>برای کاربران عمومی، ذخیره تاریخچه خاموش است. فعال‌سازی کاملاً اختیاری است و فقط پیام‌های بعد از فعال‌سازی را شامل می‌شود.</p>",
      "<details><summary><code>/history on</code> — فعال‌کردن آرشیو</summary><p>از آن لحظه، پیام‌ها و پاسخ‌های بعدی همان حساب به‌شکل رمزگذاری‌شده ذخیره می‌شوند. پیام‌های قبل از فعال‌سازی بازیابی نمی‌شوند.</p></details>",
      "<details><summary><code>/history off</code> — خاموش‌کردن و حذف</summary><p>ذخیره‌سازی را خاموش می‌کند و آرشیو ذخیره‌شده همان حساب و تنظیم فعال‌بودن را حذف می‌کند.</p></details>",
      "<details><summary><code>/history clear</code> — پاک‌سازی آرشیو فعلی</summary><p>پیام‌های آرشیوی همان حساب را پاک می‌کند، اما اگر تاریخچه فعال بوده باشد تنظیم فعال باقی می‌ماند.</p></details>",
      "<details><summary><code>/search عبارت</code> — جست‌وجوی آرشیو</summary><p>فقط آرشیو متعلق به همان حساب را جست‌وجو می‌کند. برای کاربران عمومی ابتدا باید <code>/history on</code> اجرا شده باشد. عبارت جست‌وجو حداکثر ۸۰ نویسه است.</p></details>",
      "<p><code>/clear</code> برای کاربر عمومی همانند <code>/history clear</code> است؛ برای مالک فقط تاریخچه نشست گفت‌وگوی فعال را پاک می‌کند.</p>",
      "<blockquote>گفت‌وگوهای عمومی حداکثر ۳۰ روز نگهداری می‌شوند. ربات به تاریخچه گروه‌ها یا پیام‌های کاربران دیگر دسترسی آرشیوی ندارد.</blockquote>",
    ],
    ai: [
      "<h2>🧠 مدل هوش مصنوعی</h2>",
      "<details><summary><code>/model</code> — دیدن مدل‌های مجاز</summary><p>مدل فعال و فهرست مدل‌های مجاز محیط را نشان می‌دهد. هیچ مدل خارج از فهرست مجاز قابل انتخاب نیست.</p></details>",
      "<details><summary><code>/model MODEL_ID</code> — انتخاب مدل</summary><p>یک شناسه دقیق از فهرست <code>/model</code> را وارد کن. نمونه: <code>/model @cf/meta/llama-3.2-3b-instruct</code></p></details>",
      "<h2>🗂️ نشست‌های جداگانه</h2>",
      "<details><summary><code>/session</code> — فهرست نشست‌ها</summary><p>نام و شناسه نشست‌ها را نشان می‌دهد و نشست فعال را مشخص می‌کند.</p></details>",
      "<p><code>/session new نام</code> ساخت و فعال‌کردن نشست جدید.</p><p><code>/session use ID</code> جابه‌جایی به نشست با شناسه داده‌شده.</p><p><code>/session rename ID نام جدید</code> تغییر نام نشست غیرپیش‌فرض.</p><p><code>/session delete ID</code> حذف نشست و تاریخچه آن؛ نشست پیش‌فرض محافظت می‌شود.</p>",
      "<h2>🧭 تحلیل هدف</h2>",
      "<details><summary><code>/intent هدف</code> — پیش‌نمایش برنامه</summary><p>هدف، فرض‌ها، محدودیت‌ها، اطلاعات ناقص، معیارهای پذیرش و مراحل پیشنهادی را تحلیل می‌کند. ورودی حداکثر ۱۰۰۰ نویسه.</p><p>این فرمان فقط پیش‌نمایش می‌سازد؛ Task، ابزار یا عملیات خارجی را اجرا نمی‌کند.</p></details>",
      "<h2>🌐 ابزارهای متنی</h2>",
      "<p><code>/translate زبان | متن</code> ترجمه به زبان مقصد. نمونه: <code>/translate English | سلام، امروز حالت چطور است؟</code></p>",
      "<p><code>/summarize متن</code> خلاصه‌سازی متن حداکثر ۱۸۰۰ نویسه.</p>",
    ],
    work: [
      "<h2>📌 وظایف</h2>",
      "<p><code>/task عنوان کار</code> — ثبت وظیفه. نمونه: <code>/task مرور درس شبکه</code></p>",
      "<p><code>/tasks</code> — نمایش حداکثر ۱۰ وظیفه باز.</p>",
      "<p><code>/done TASK_ID</code> — تکمیل وظیفه با شناسه ۸ رقمی. نمونه: <code>/done a1b2c3d4</code></p>",
      "<h2>🧠 یادداشت‌های رمزگذاری‌شده</h2>",
      "<p><code>/memory متن</code> — ذخیره یادداشت خصوصی تا ۱۲۰۰ نویسه.</p>",
      "<p><code>/memories</code> — نمایش حداکثر ۱۰ یادداشت اخیر.</p>",
      "<p><code>/forget MEMORY_ID</code> — حذف یک یادداشت با شناسه ۸ رقمی؛ این فرمان همه یادداشت‌ها را پاک نمی‌کند.</p>",
      "<h2>⏰ یادآوری</h2>",
      "<p><code>/remind YYYY-MM-DDTHH:MM:SS+01:00 | متن</code></p>",
      "<p>زمان باید ISO-8601 و دارای اختلاف منطقه زمانی باشد و بین یک دقیقه تا یک سال آینده قرار بگیرد.</p>",
      "<p>نمونه: <code>/remind 2026-12-10T18:30:00+01:00 | تمرین پایتون</code></p>",
      "<p><code>/reminders</code> — فهرست یادآوری‌های فعال (زمان‌ها به UTC نمایش داده می‌شوند).</p>",
      "<p><code>/cancelremind REMINDER_ID</code> — لغو یادآوری فعال با شناسه ۸ رقمی.</p>",
      "<blockquote>وظایف، حافظه و یادآوری‌های این بخش فقط در فضای خصوصی مالک هستند.</blockquote>",
    ],
    business: [
      "<h2>🏢 مرکز کنترل Telegram Business</h2>",
      "<p><code>/biz</code> — پنل تعاملی تنظیمات Business و وضعیت قابلیت‌ها.</p>",
      "<p><code>/bizpause</code> — توقف اضطراری همه خودکارسازی‌ها (پیشنهاد AI، پاسخ غیبت و خواندن خودکار) بدون حذف اتصال یا پاسخ‌های آماده.</p>",
      "<h2>🧠 پیشنهاد هوشمند پاسخ فارسی</h2>",
      "<p><code>/bizassist on</code> — برای پیام‌های جدید مشتری، سه پیش‌نویس فارسی (دوستانه، رسمی و کوتاه) تولید می‌کند. متن مشتری برای تولید پیشنهاد به Workers AI ارسال می‌شود؛ پاسخ فقط پس از انتخاب دکمه توسط مالک و تأیید مجدد مجوز <code>can_reply</code> به مشتری ارسال می‌شود. هیچ ارسال خودکاری در این حالت انجام نمی‌شود.</p>",
      "<p><code>/bizassist off</code> — خاموش‌کردن پیشنهاد هوشمند. پیش‌فرض خاموش است.</p>",
      "<h2>⚡ پاسخ‌های آماده</h2>",
      "<p><code>/bizquick add thanks | از پیام شما سپاسگزاریم.</code> — ذخیره پاسخ رمزگذاری‌شده با کلید کوتاه. حداکثر ۲۰ مورد.</p>",
      "<p><code>/bizquick</code> — فهرست پاسخ‌ها. <code>/bizquick del thanks</code> — حذف یک مورد.</p>",
      "<p>در حساب Business روی پیام مشتری Reply کن و <code>/bizquick thanks</code> بفرست؛ پاسخ به همان پیام متصل خواهد بود.</p>",
      "<h2>📬 مدیریت پیام</h2>",
      "<p><code>/bizreadmode on</code> — علامت‌گذاری پیام‌های ورودی جدید به‌عنوان خوانده‌شده، فقط با مجوز <code>can_read_messages</code>. <code>/bizreadmode off</code> برای توقف.</p>",
      "<p>روی یک پیام مشتری Reply کن و <code>/bizread</code> بفرست تا همان پیام خوانده‌شده علامت بخورد.</p>",
      "<p><code>/bizsummarize</code> — خلاصه فارسی پیام انتخاب‌شده را فقط برای مالک ارسال می‌کند.</p>",
      "<p><code>/biztranslate LANGUAGE</code> — ترجمه پیام انتخاب‌شده را فقط برای مالک می‌فرستد. نمونه: <code>/biztranslate English</code> یا <code>/biztranslate فارسی</code>.</p>",
      "<h2>🎨 استیکر</h2>",
      "<p><code>/bizsticker</code> روی پیام استیکر موجود، همان استیکر را از حساب Business در همان گفتگو دوباره می‌فرستد. تبدیل هر متن یا تصویر به فایل استیکر WEBP واقعی هنوز جزو این نسخه نیست.</p>",
      "<h2>⚙️ اتصال و پروفایل</h2>",
      "<p><code>/bizstatus</code> — آخرین اتصال و مجوزهای ثبت‌شده.</p>",
      "<p><code>/bizafk set متن</code>، <code>/bizafk on</code> و <code>/bizafk off</code> — پاسخ‌گوی ساده غیبت با محدودیت چهار ساعت برای هر مخاطب. در حالت AI روشن، پاسخ‌گوی غیبت اجرا نمی‌شود تا دو پاسخ به یک پیام ارسال نشود.</p>",
      "<p><code>/bizbio متن</code> و <code>/bizname نام | نام خانوادگی</code> — ویرایش پروفایل Business فقط با مجوز زندهٔ متناظر.</p>",
      "<blockquote>پیام مشتری به حافظه مالک، ابزارها، فرمان‌های خصوصی یا گفتگوهای EL_AI راه پیدا نمی‌کند. قابلیت‌های Business فقط با مجوز زنده همان اتصال انجام می‌شوند.</blockquote>",
      "<footer>تنظیمات ذخیره‌شده رمزگذاری می‌شوند. پیشنهاد AI پیش‌فرض خاموش است و هر ارسال به انتخاب مالک نیاز دارد.</footer>",
    ],
    tools: [
      "<h2>🧰 فهرست ابزارها</h2>",
      "<p><code>/tools_local</code> — فهرست ابزارهای ثبت‌شده، اثر و محدودیت هر کدام را نشان می‌دهد. نام قدیمی <code>/tools-local</code> نیز همچنان پذیرفته می‌شود.</p>",
      "<h2>🧮 ابزارهای قطعی</h2>",
      "<p><code>/calc 12 * (3 + 4)</code> — محاسبه قطعی یک عبارت ریاضی؛ کد دلخواه اجرا نمی‌شود.</p>",
      "<p><code>/textstats متن موردنظر</code> — شمارش و تحلیل ساختاری متن.</p>",
      "<p><code>/jsoncheck {&quot;ok&quot;:true,&quot;count&quot;:3}</code> — اعتبارسنجی ساختار JSON؛ محتوای دلخواه اجرا نمی‌شود.</p>",
      "<h2>📖 پژوهش محدود و انتخابی</h2>",
      "<p><code>/research fa | python</code> — بازیابی مقاله از فهرست موضوع‌های آموزشی منتخب.</p>",
      "<p>موضوع‌های مجاز: python، software_engineering، artificial_intelligence، machine_learning، computer_networking، linux، mathematics، astronomy، geography، technical_english. جست‌وجوی URL دلخواه پشتیبانی نمی‌شود.</p>",
      "<h2>📊 نظرسنجی و آزمون</h2>",
      "<p><code>/poll پرسش | گزینه ۱ ; گزینه ۲</code> — نظرسنجی ناشناس با پاسخ تکی.</p>",
      "<p><code>/quiz پرسش | پاسخ درست ; گزینه دیگر</code> — آزمون؛ گزینه اول پاسخ درست است.</p>",
      "<p>۲ تا ۱۲ گزینه لازم است؛ پرسش حداکثر ۳۰۰ و هر گزینه حداکثر ۱۰۰ واحد UTF-16. نتیجه ارسال نامشخص به‌صورت خودکار تکرار نمی‌شود تا نظرسنجی تکراری ساخته نشود.</p>",
      "<footer>این ابزارها فقط برای مالک و در گفت‌وگوی خصوصی فعال هستند.</footer>",
    ],
  };
  const heading = {
    start: "🧭 شروع سریع",
    public: "🌐 فرمان‌های عمومی",
    privacy: "🔐 حریم خصوصی",
    ai: "🧠 دستیار و هوش مصنوعی",
    work: "📋 وظایف، حافظه و یادآوری",
    tools: "🧮 ابزارها و آزمون",
    business: "🏢 دستیار Telegram Business",
  }[selected];
  const intro = {
    start: "🚀 از این صفحه شروع کن؛ مسیر استفاده از ربات در چند قدم ساده توضیح داده شده است.",
    public: "🌍 فرمان‌هایی که برای استفاده عمومی و اطلاعات حساب خودت در دسترس هستند.",
    privacy: "🛡️ انتخاب‌های ذخیره‌سازی و کنترل داده‌ها در اختیار خودت است.",
    ai: "🧠 تنظیمات مدل و ابزارهای گفت‌وگوی هوشمند، فقط در محدوده مجاز مالک.",
    work: "📌 مدیریت وظایف، یادداشت‌های خصوصی و یادآوری‌های زمان‌دار.",
    tools: "🧰 ابزارهای قطعی و پژوهش محدود؛ همراه با ورودی نمونه و محدودیت‌ها.",
    business: "🏢 پاسخ‌گویی هوشمند و کنترل‌شده از طریق اتصال رسمی Telegram Business.",
  }[selected];
  return [
    "<h1>📚 راهنمای MR_SIAVASH_EL_AI</h1>",
    "<blockquote>" + intro + "</blockquote>",
    "<h2>" + heading + "</h2>",
    ...(content[selected] || content.start),
  ].join("");
}
export function buildProfileRichHtml(profile, stats, historyEnabled) {
  const name = escapeTelegramRichHtml([profile?.firstName, profile?.lastName].filter(Boolean).join(" ") || "ثبت نشده");
  const username = profile?.username ? "@" + escapeTelegramRichHtml(profile.username) : "تنظیم نشده";
  const userId = escapeTelegramRichHtml(profile?.id ?? "نامشخص");
  const language = escapeTelegramRichHtml(profile?.languageCode || "ارسال نشده");
  const hasStats = stats && typeof stats === "object";
  const count = safeNumber(stats?.total_messages);
  const userMessages = safeNumber(stats?.user_messages);
  const aiMessages = safeNumber(stats?.assistant_messages);
  const archiveContent = hasStats
    ? "<table bordered striped><tr><td>✉️ پیام‌های ثبت‌شده شما: </td><td><b>" + userMessages + "</b></td></tr><tr><td>🤖 پاسخ‌های ثبت‌شده EL_AI: </td><td><b>" + aiMessages + "</b></td></tr><tr><td>📦 مجموع رکوردها</td><td><b>" + count + "</b></td></tr></table>"
    : historyEnabled
      ? "<blockquote>⚠️ تاریخچه فعال است، اما آمار در حال حاضر قابل دریافت نیست.</blockquote>"
      : "<blockquote>🔒 آرشیو این حساب خاموش است. برای ذخیره پیام‌های بعدی، با انتخاب خودت <code>/history on</code> را ارسال کن.</blockquote>";
  const first = stats?.first_message_at ? escapeTelegramRichHtml(formatRichDate(stats.first_message_at)) : "ثبت نشده";
  const last = stats?.last_message_at ? escapeTelegramRichHtml(formatRichDate(stats.last_message_at)) : "ثبت نشده";
  return [
    "<h1>👤 پروفایل کاربری</h1>",
    "<blockquote>✨ نمای کلی حساب تلگرام متصل به دستیار</blockquote>",
    "<h2>🪪 اطلاعات حساب</h2>",
    "<table bordered striped><tr><td>نام نمایشی</td><td><b>" + name + "</b></td></tr><tr><td>نام کاربری</td><td>" + username + "</td></tr><tr><td>شناسه عددی خودت:</td><td><code>" + userId + "</code></td></tr><tr><td>زبان تلگرام</td><td>" + language + "</td></tr><tr><td>تاریخ ساخت حساب: </td><td>از Bot API قابل دریافت نیست</td></tr></table>",
    "<h2>📊 فعالیت در EL_AI</h2>",
    archiveContent,
    "<details><summary>🕒 جزئیات زمان‌بندی</summary><p>🌱 اولین رکورد: " + first + "</p><p>🕘 آخرین رکورد: " + last + "</p></details>",
    "<footer>" + (historyEnabled ? "🟢 تاریخچه شخصی فعال است" : "⚪️ تاریخچه شخصی خاموش است") + " · این گزارش فقط پیام‌های گفت‌وگوی همین حساب با EL_AI و اطلاعات قابل مشاهده همین حساب را نشان می‌دهد.</footer>",
  ].join("");
}

export function buildStatsRichHtml(stats, historyEnabled = true) {
  const total = safeNumber(stats?.total_messages);
  const user = safeNumber(stats?.user_messages);
  const assistant = safeNumber(stats?.assistant_messages);
  const first = stats?.first_message_at ? escapeTelegramRichHtml(formatRichDate(stats.first_message_at)) : "ثبت نشده";
  const last = stats?.last_message_at ? escapeTelegramRichHtml(formatRichDate(stats.last_message_at)) : "ثبت نشده";
  const status = historyEnabled
    ? "<blockquote>🟢 آرشیو شخصی فعال است؛ آمار زیر مربوط به داده‌های ذخیره‌شده همین حساب است.</blockquote>"
    : "<blockquote>🔒 آرشیو شخصی خاموش است؛ این گزارش ممکن است خالی باشد. برای ذخیره پیام‌های بعدی، <code>/history on</code> را بفرست.</blockquote>";
  return [
    "<h1>📊 گزارش فعالیت</h1>",
    "<p>نمای کلی گفت‌وگوی شخصی شما با <b>MR_SIAVASH_EL_AI</b></p>",
    status,
    "<h2>📈 خلاصه آماری</h2>",
    "<table bordered striped><tr><td>💬 مجموع پیام‌ها</td><td><b>" + total + "</b></td></tr><tr><td>👤 پیام‌های شما</td><td><b>" + user + "</b></td></tr><tr><td>🤖 پاسخ‌های دستیار</td><td><b>" + assistant + "</b></td></tr></table>",
    "<details><summary>🗓️ بازه فعالیت</summary><p>⏮️ اولین پیام ثبت‌شده: " + first + "</p><p>⏭️ آخرین پیام ثبت‌شده: " + last + "</p></details>",
    "<footer>🛡️ حریم خصوصی: این آمار فقط متعلق به حساب فعلی است و نمایانگر فعالیت شما در کل تلگرام نیست.</footer>",
  ].join("");
}

export function buildSearchRichHtml(query, matches) {
  const rows = (Array.isArray(matches) ? matches : []).slice(0, 6);
  const body = rows.length
    ? rows.map((item, index) => "<details><summary>🔎 نتیجه " + (index + 1) + " · " + escapeTelegramRichHtml(item.role === "user" ? "پیام شما" : "پاسخ EL_AI") + "</summary><p>" + escapeTelegramRichHtml(item.excerpt) + "</p><footer>🕒 " + escapeTelegramRichHtml(item.timestamp) + "</footer></details>").join("")
    : "<blockquote>📭 نتیجه‌ای پیدا نشد. عبارت دیگری را امتحان کن یا ابتدا فعال‌بودن آرشیو شخصی را بررسی کن.</blockquote>";
  return [
    "<h1>🔎 جست‌وجوی آرشیو</h1>",
    "<p>عبارت جست‌وجو: <b>" + escapeTelegramRichHtml(query) + "</b></p>",
    "<blockquote>📌 " + rows.length + " نتیجه از آرشیو خصوصی همین حساب نمایش داده می‌شود.</blockquote>",
    body,
    "<footer>🔐 فقط پیام‌های آرشیو شخصی شما جست‌وجو شده‌اند؛ هیچ گروه یا حساب دیگری بررسی نشده است.</footer>",
  ].join("");
}

export function buildGroupRichHtml(chat, memberCount, adminCount) {
  const rawUsername = typeof chat?.username === "string" ? chat.username.replace(/^@/, "") : "";
  const username = rawUsername ? "@" + escapeTelegramRichHtml(rawUsername) : "عمومی نیست";
  const countLabel = (value) => Number.isSafeInteger(value) && value >= 0 ? value.toLocaleString("en-US") : "در دسترس نیست";
  const groupType = escapeTelegramRichHtml(chat?.type || "نامشخص");
  const title = escapeTelegramRichHtml(chat?.title || "بدون عنوان");
  return [
    "<h1>🏘️ گزارش گروه یا کانال</h1>",
    "<blockquote>📡 اطلاعات فعلی و مجاز مقصد تلگرامی</blockquote>",
    "<h2>🪪 مشخصات مقصد</h2>",
    "<p><b>" + title + "</b></p>",
    "<table bordered striped><tr><td>🧩 نوع گفتگو</td><td>" + groupType + "</td></tr><tr><td>🔗 نام کاربری</td><td>" + username + "</td></tr><tr><td>🆔 شناسه مقصد</td><td><code>" + escapeTelegramRichHtml(chat?.id ?? "نامشخص") + "</code></td></tr></table>",
    "<h2>👥 آمار اعضا</h2>",
    "<table bordered striped><tr><td>👤 تعداد اعضا: </td><td><b>" + countLabel(memberCount) + "</b></td></tr><tr><td>🛡️ تعداد مدیران: </td><td><b>" + countLabel(adminCount) + "</b></td></tr></table>",
    chat?.description ? "<h2>📝 توضیحات</h2><p>" + escapeTelegramRichHtml(chat.description) + "</p>" : "",
    "<footer>🔒 فقط اطلاعات عمومی فعلی و آمار مجاز نمایش داده می‌شود. فهرست اعضا، حساب‌های شخصی و تاریخچه نام‌های قبلی افراد بررسی نمی‌شود.</footer>",
  ].join("");
}

export function buildStickerRichHtml(sticker, stickerSet) {
  const format = sticker?.isVideo ? "🎬 ویدئویی" : sticker?.isAnimated ? "✨ متحرک" : "🖼️ ثابت";
  const dimensions = sticker?.width && sticker?.height
    ? safeNumber(sticker.width) + " × " + safeNumber(sticker.height) + " px"
    : "نامشخص";
  return [
    "<h1>🎨 مشخصات استیکر</h1>",
    "<blockquote>✨ جزئیات فایل استیکر ارسالی</blockquote>",
    "<table bordered striped><tr><td>😀 ایموجی</td><td><b>" + escapeTelegramRichHtml(sticker?.emoji || "ثبت نشده") + "</b></td></tr><tr><td>📐 ابعاد</td><td>" + dimensions + "</td></tr><tr><td>🎞️ قالب</td><td>" + format + "</td></tr><tr><td>📦 بسته</td><td>" + escapeTelegramRichHtml(sticker?.setName || "بدون بسته") + "</td></tr></table>",
    stickerSet ? "<h2>📚 اطلاعات بسته</h2><table bordered striped><tr><td>عنوان بسته</td><td>" + escapeTelegramRichHtml(stickerSet.title || "ثبت نشده") + "</td></tr><tr><td>تعداد استیکرهای بسته: </td><td><b>" + safeNumber(stickerSet.count) + "</b></td></tr></table>" : "<blockquote>ℹ️ اطلاعات بسته استیکر در دسترس نبود یا این استیکر به بسته عمومی متصل نیست.</blockquote>",
    "<footer>🛡️ شناسه فایل و اطلاعات سازنده نمایش داده نمی‌شود؛ اطلاعات خصوصی سازنده افشا نمی‌شود.</footer>",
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
