"""Telegram message router with explicit public/owner command boundaries."""

from __future__ import annotations

from el_ai.capabilities import format_capability_catalogue
from el_ai.telegram.access import AccessController


class MessageRouter:
    def __init__(self, access: AccessController, *, client_id: str | None = None) -> None:
        self._access = access
        self._client_id = client_id

    def allow_media(self, message: dict) -> bool:
        """Authorize one bounded media update through the same private-chat policy."""
        sender = message.get("from") or {}
        chat = message.get("chat") or {}
        user_id = sender.get("id") if isinstance(sender.get("id"), int) and not isinstance(sender.get("id"), bool) else None
        chat_id = chat.get("id")
        chat_type = chat.get("type") if isinstance(chat.get("type"), str) else None
        has_supported_media = any(
            isinstance(message.get(field), dict)
            or (field == "photo" and isinstance(message.get(field), list))
            for field in ("document", "photo", "audio", "voice")
        )
        if (
            not has_supported_media
            or user_id is None
            or isinstance(chat_id, bool)
            or not isinstance(chat_id, int)
            or chat_id != user_id
        ):
            return False
        return self._access.allow_message(user_id=user_id, chat_type=chat_type)

    def is_owner_message(self, message: dict) -> bool:
        """Return whether the sender is in the configured owner allowlist."""
        sender = message.get("from") or {}
        user_id = sender.get("id")
        if isinstance(user_id, bool) or not isinstance(user_id, int):
            return False
        return self._access.is_owner(user_id)

    def route(self, message: dict) -> str | None:
        sender = message.get("from") or {}
        chat = message.get("chat") or {}
        user_id = sender.get("id") if isinstance(sender.get("id"), int) else None
        chat_type = chat.get("type") if isinstance(chat.get("type"), str) else None
        if not self._access.allow_message(user_id=user_id, chat_type=chat_type):
            return None
        text = message.get("text")
        if not isinstance(text, str):
            return "در نسخهٔ فعلی فقط پیام متنی پشتیبانی می‌شود."
        normalized = text.strip()
        if not normalized:
            return "پیام خالی است؛ لطفاً متن درخواست را ارسال کن."
        command = normalized.split(maxsplit=1)[0].split("@", 1)[0].lower()
        owner = self._access.is_owner(user_id)
        if command == "/start":
            return (
                "سلام! ✨ من MR_SIAVASH_EL_AI هستم. برای راهنما /help را بفرست."
                if owner
                else "سلام! به MR_SIAVASH_EL_AI خوش آمدی. برای راهنما /help را بفرست."
            )
        if command == "/help":
            common = "/start — شروع\n/help — راهنما\n/capabilities [DOMAIN|all|domains] — فهرست قابلیت‌ها و وضعیت آن‌ها\nحالت Inline — @نام_ربات متن موردنظر را برای ارسال در هر گفتگو آماده می‌کند\n/draw توضیح تصویر — تولید تصویر با هوش مصنوعی\n/zipinfo — گزارش امن محتوای ZIP\n/pdfcompress — فشرده‌سازی PDF با کپشن فایل\n/ocr و /qr — خواندن متن و QR از تصویر\n/gray /blur /sharpen /rotate — ویرایش محدود تصویر\n/webp — تبدیل GIF متحرک به WebP\n/spatial [چرخش] [بازتاب] — افکت فضایی صوت؛ /spatial hrtf [چرخش] [ارتفاع] — HRTF مخصوص مالک\n/poll پرسش | گزینه ۱ ; گزینه ۲ — نظرسنجی\n/quiz پرسش | پاسخ درست ; گزینه دیگر — آزمون\n/irnid کد ملی — بررسی رقم کنترلی\n/wordle — بازی روزانهٔ کلمهٔ فارسی\n/trivia — مسابقهٔ دانستنی روزانه\n/profile — پروفایل و سطح کاربری\n/achievements — دستاوردها\n/leaderboard — رتبه‌بندی ناشناس\n/export — خروجی JSON داده‌های محلی حساب شما"
            owner_commands = (
                "\n/owner — وضعیت دسترسی مالک"
                "\n/preferences — پروفایل شخصی، زبان، سبک پاسخ، اهداف و خروجی گرفتن"
                "\n/session — نشست‌های خصوصی: enable, list, history, new, pause, resume, delete"
                "\n/context QUERY — بازیابی شواهد حافظه و دانش خصوصی از HUB"
                "\n/doctor — بررسی امن تنظیمات و آمادگی اجرا"
                "\n/pairinfo — شناسه اتصال Hub"
                "\n/pair CODE — اتصال امن به Hub"
                "\n/hub — وضعیت اتصال"
                "\n/tools — کاتالوگ فقط‌خواندنی ابزارهای ثبت‌شده در Hub"
                "\n/models — فهرست فقط‌خواندنی مدل‌ها و ارائه‌دهندگان پیکربندی‌شده در Hub"
                "\n/tasks [STATUS] [CURSOR] — فهرست صفحه‌بندی‌شده وظایف این ربات"
                "\n/note TAGS | CONTENT — ذخیره یادداشت خصوصی در Hub"
                "\n/notes [LIMIT] — فهرست یادداشت‌های خصوصی"
                "\n/todo add [priority] | TITLE | [DEADLINE_ISO] — افزودن کار شخصی"
                "\n/todo list [all|queued|succeeded|cancelled] — فهرست کارها"
                "\n/todo done TODO_ID — تکمیل کار"
                "\n/todo cancel TODO_ID — لغو کار"
                "\n/pomodoro start [دقیقه] — شروع تایمر تمرکز"
                "\n/pomodoro status — زمان باقی‌مانده"
                "\n/pomodoro stop — توقف تایمر"
                "\n/bookmark add TAG1,TAG2 | URL | [TITLE] — ذخیره نشانک"
                "\n/bookmark list [TAG] — فهرست نشانک‌ها"
                "\n/bookmark search TEXT — جست‌وجوی نشانک‌ها"
                "\n/bookmark delete BOOKMARK_ID — حذف نشانک" +
                "\n/shelf — فهرست کتابخانه فایل خصوصی و رمزگذاری‌شده" +
                "\n/shelf save TAGS | TITLE — ذخیره صریح یک Document در کتابخانه محلی" +
                "\n/shelf search QUERY — جست‌وجو در عنوان و برچسب فایل‌ها" +
                "\n/shelf get FILE_ID — دریافت فایل" +
                "\n/shelf delete FILE_ID — حذف فایل ذخیره‌شده"
                "\n/habit add NAME — افزودن عادت"
                "\n/habit check NAME — ثبت انجام امروز"
                "\n/habit list — فهرست و زنجیرهٔ فعلی"
                "\n/habit stats NAME — آمار زنجیره"
                "\n/habit delete NAME — حذف عادت"
                "\n/habit timezone IANA — تنظیم منطقهٔ زمانی"
                "\n/remind WHEN | MESSAGE — ساخت یادآور"
                "\n/reminders — فهرست یادآورهای فعال"
                "\n/memory QUERY — جست‌وجوی حافظه"
                "\n/memoryentry MEMORY_ID — مشاهده یک یادداشت پیش از تأیید"
                "\n/memoryapprove MEMORY_ID — تأیید صریح همان یادداشت با مجوز جداگانه"
                "\n/memorydream — بازبینی تکراری‌های حافظه بدون تغییر خودکار"
                "\n/memorycheck — بررسی تناقض‌ها و یادداشت‌های تأییدنشده"
                "\n/task TYPE | DESCRIPTION — ثبت وظیفه"
                "\n/taskstatus TASK_ID — مشاهده وضعیت وظیفه ثبت‌شده"
                "\n/taskprogress TASK_ID — گزارش پیشرفت و رویدادهای اخیر وظیفه"
                "\n/taskplan TYPE | STEP 1 ; STEP 2 — پیش‌نمایش طرح چندمرحله‌ای"
                "\n/intent [local|remote] GOAL — تحلیل ساختاریافتهٔ هدف؛ بدون ذخیره یا اجرا"
                "\n/agentplan [local|remote] TYPE | GOAL — ساخت طرح با هوش مصنوعی؛ بدون اجرای خودکار"
                "\n/taskplanrun PLAN_ID — ثبت صریح مراحل طرح در Hub"
                "\n/taskplans — فهرست طرح‌های ذخیره‌شده"
                "\n/taskplanstatus PLAN_ID — وضعیت همه مراحل یک طرح"
                "\n/taskplanwatch PLAN_ID — پایش همه مراحل فعال یک طرح"
                "\n/taskplancancel PLAN_ID CONFIRM — لغو گروهی مراحل لغوپذیر"
                "\n/taskplanpause PLAN_ID — مکث ارسال مراحل جدید؛ وظایف ثبت‌شده ادامه دارند"
                "\n/taskplanresume PLAN_ID CONFIRM — ادامهٔ صریح طرح مکث‌شده"
                "\n/taskplanspauseall CONFIRM — توقف ارسال مرحله‌های همه طرح‌های مالک"
                "\n/taskplansresumeall CONFIRM — ادامه ارسال مرحله‌های طرح‌های مالک"
                "\n/taskplanevaluate PLAN_ID — ارزیابی فقط‌خواندنی شواهد نتایج طرح"
                "\n/taskhistory TASK_ID [CURSOR] — تاریخچه صفحه‌بندی‌شده وظیفه"
                "\n/taskwatch TASK_ID — دریافت اعلان تغییر وضعیت وظیفه"
                "\n/taskunwatch TASK_ID — توقف اعلان‌های وظیفه"
                "\n/taskwatches — فهرست پایش‌های فعال"
                "\n/taskresult TASK_ID — دریافت نتیجه نهایی وظیفه"
                "\n/taskcancel TASK_ID — لغو وظیفه در صف یا منتظر تأیید"
                "\n/videoproviders — وضعیت ارائه‌دهندگان تولید ویدئو"
                "\n/videoroute SECONDS ASPECT [720p|1080p] [remote-ok spend-ok USD_CAP] — پیش‌نمایش مسیر"
                "\n/videohistory [CURSOR] — تاریخچه صفحه‌بندی‌شده تولید ویدئو"
                "\n/videostatus GENERATION_ID — وضعیت یک تولید ویدئو"
                "\n/videocancel GENERATION_ID — لغو تولید پیش از ارسال به ارائه‌دهنده"
                "\n/videodrafts ANALYSIS_ID — فهرست Draftهای آمادهٔ رندر"
                "\n/videorenders [CURSOR] — تاریخچه صفحه‌بندی‌شده رندرهای محلی"
                "\n/videorendercheck DRAFT_ID — بررسی آمادگی محلی پیش از ثبت رندر"
                "\n/videorender DRAFT_ID — ثبت رندر قطعی محلی با FFmpeg"
                "\n/videorenderdownload RENDER_ID — ارسال فایل MP4 خصوصی در تلگرام"
                "\n/videorenderstatus RENDER_ID — وضعیت رندر محلی"
                "\n/videorendercancel RENDER_ID — لغو یا توقف رندر محلی"
                "\n/videoscenes ASSET_ID [THRESHOLD] [MAX_CHANGES] — تحلیل برش‌های محلی ویدئو"
                "\n/videoscenestatus JOB_ID — وضعیت تحلیل صحنه"
                "\n/videoscenecancel JOB_ID — لغو تحلیل صحنه"
                "\n/videoscenehistory [CURSOR] — تاریخچه تحلیل صحنه"
                "\n/videosceneexport JOB_ID — خروجی CSV زمان‌های برش"
                "\n/openmontage CONTENT_DRAFT_ID — دریافت بستهٔ تحویل تولید محتوا به OpenMontage"
                "\n/health — وضعیت و آمار زنده ربات (فقط مالک)"
                "\n/analytics — گزارش تجمیعی استفاده (فقط مالک)"
                "\n/site QUERY — پرسش عمومی از دانش سایت"
            )
            public_help = "\nارسال پرسش متنی — دریافت پاسخ از دانش عمومی سایت"
            return common + (owner_commands if owner else public_help)
        if command == "/capabilities":
            return format_capability_catalogue(include_aliases=owner)
        if command == "/analytics" and not owner:
            return None
        if command == "/pairinfo":
            if not owner:
                return None
            return (
                f"Telegram ID: {user_id}\n"
                f"EL_AI Client ID: {self._client_id or 'not initialized'}\n"
                "این شناسه‌ها را فقط در پنل محلی Hub برای ساخت Pairing Challenge استفاده کن."
            )
        if command == "/owner":
            return (
                "دسترسی مالک تأیید شد. قابلیت‌های خصوصی فقط از طریق مجوزهای فعال Hub قابل استفاده‌اند."
                if owner
                else None
            )
        if command == "/preferences":
            return (
                "برای مدیریت پروفایل شخصی از /preferences استفاده کن."
                if owner
                else "تنظیمات شخصی فقط برای مالک ربات فعال است."
            )
        if command.startswith("/"):
            return "این دستور در نسخهٔ فعلی فعال نیست. /help را ببین."
        if owner:
            return "پیامت دریافت شد. برای پرسش از دانش عمومی سایت از /site استفاده کن."
        return "دستیار عمومی در حال آماده‌سازی است. فعلاً از /help برای دیدن امکانات فعال استفاده کن."
