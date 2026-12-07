"""Versioned, truthful catalogue for requested Telegram capabilities.

A catalogue entry is not an implementation claim. Features stay unavailable until
their runtime adapter, authorization, tests and acceptance evidence are merged.
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class Capability:
    id: int
    key: str
    title: str
    domain: str
    owner: str = "el_ai"
    status: str = "planned"
    public: bool = False
    alias_of: int | None = None


_ROWS = (
    (1, "inline_mode", "Telegram Inline Mode", "telegram"),
    (2, "ai_image", "تولید تصویر با هوش مصنوعی", "media"),
    (3, "persian_tts", "تبدیل متن فارسی به گفتار", "media"),
    (4, "persian_ocr", "تشخیص متن فارسی از تصویر", "media"),
    (5, "image_edit", "ویرایش تصویر", "media"),
    (6, "background_removal", "حذف پس‌زمینه", "media"),
    (7, "poll_quiz", "نظرسنجی و آزمون تلگرامی", "telegram"),
    (8, "animated_sticker", "تبدیل GIF به استیکر متحرک", "media"),
    (9, "rss_reader", "خواندن و پایش RSS", "monitoring"),
    (10, "url_monitor", "پایش تغییرات وب‌سایت", "monitoring"),
    (11, "crypto_alert", "هشدار قیمت رمزارز", "monitoring"),
    (12, "weather_prayer", "آب‌وهوا و اوقات شرعی", "monitoring"),
    (13, "iran_post", "رهگیری مرسوله پستی ایران", "iran"),
    (14, "price_watch", "پایش قیمت فروشگاه‌ها", "iran"),
    (15, "social_monitor", "پایش شبکه‌های اجتماعی با API رسمی", "monitoring"),
    (16, "pdf_tools", "ادغام، جداسازی و فشرده‌سازی PDF", "files"),
    (17, "format_conversion", "تبدیل فرمت فایل", "files"),
    (18, "zip_tools", "ساخت و استخراج ZIP", "files"),
    (19, "persian_pdf", "ساخت PDF فارسی", "files"),
    (20, "qr_barcode", "خواندن QR و بارکد", "files"),
    (21, "reminders", "یادآور زبان طبیعی", "productivity"),
    (22, "notes", "یادداشت برچسب‌دار", "productivity"),
    (23, "todos", "فهرست کارها و یادآورها", "productivity"),
    (24, "pomodoro", "تایمر پومودورو", "productivity"),
    (25, "habits", "پیگیری عادت‌ها", "productivity"),
    (26, "bookmarks", "مدیریت نشانک‌ها", "productivity"),
    (27, "personal_wiki", "دانش‌نامه شخصی", "productivity"),
    (28, "email_send", "ارسال ایمیل با تأیید صریح", "productivity"),
    (29, "translation", "ترجمه خودکار", "language"),
    (30, "proofreading", "غلط‌گیری فارسی و انگلیسی", "language"),
    (31, "multilingual_tts", "گفتار چندزبانه و انتخاب صدا", "language"),
    (32, "xp_levels", "امتیاز و سطح", "gamification"),
    (33, "achievements", "دستاوردها", "gamification"),
    (34, "daily_streak", "زنجیره فعالیت روزانه", "gamification"),
    (35, "leaderboard", "جدول رتبه‌بندی", "gamification"),
    (36, "trivia", "مسابقه اطلاعات عمومی روزانه", "gamification"),
    (37, "persian_wordle", "وردل فارسی", "gamification"),
    (38, "welcome", "خوش‌آمدگویی گروه", "groups"),
    (39, "captcha", "کپچای ضدربات", "groups"),
    (40, "anti_spam", "ضداسپم و کنترل Flood", "groups"),
    (41, "moderation", "اخطار، سکوت و مسدودسازی", "groups"),
    (42, "group_rules", "قوانین و پذیرش اعضا", "groups"),
    (43, "command_chains", "زنجیره فرمان‌های عامل", "agent"),
    (44, "context_replies", "پاسخ با زمینه مجاز", "agent"),
    (45, "ai_planner", "برنامه‌ریز هوشمند", "agent"),
    (46, "iran_post_alias", "نام جایگزین رهگیری پست", "iran"),
    (47, "card_bin", "شناخت بانک از پیش‌شماره کارت", "iran"),
    (48, "national_id_checksum", "اعتبارسنجی الگوریتمی کد ملی", "iran"),
    (49, "vehicle_plate", "استعلام مجاز پلاک", "iran"),
    (50, "price_watch_alias", "نام جایگزین پایش قیمت", "iran"),
    (51, "analytics", "داشبورد تحلیل استفاده", "data"),
    (52, "json_export", "خروجی JSON", "data"),
    (53, "import_restore", "ورود و بازیابی داده", "data"),
    (54, "encrypted_notes", "یادداشت رمزگذاری‌شده", "data"),
    (55, "tier_limits", "محدودیت بر اساس سطح کاربری", "platform"),
    (56, "daily_quotas", "سهمیه روزانه کاربر", "platform"),
    (57, "public_api", "رابط برنامه‌نویسی عمومی", "platform"),
    (58, "web_dashboard", "داشبورد تحت وب", "platform"),
    (59, "conversation_sessions", "گفت‌وگوهای چندنشستی و تاریخچهٔ خصوصی", "agent"),
    (60, "structured_intent_preview", "تحلیل ساختاریافتهٔ هدف و قصد", "agent"),
    (61, "private_context_assembly", "گردآوری شواهد حافظه و دانش خصوصی", "agent"),
)

ALIASES = {46: 13, 50: 14}
CATALOGUE = tuple(
    Capability(
        *row,
        status="configured" if row[0] in {1, 2} else ("partial" if row[0] in {4, 5, 8, 16, 18, 20, 21, 23, 51, 52, 59, 60, 61} else ("implemented" if row[0] in {7, 22, 24, 25, 26, 32, 33, 34, 35, 36, 37, 48} else "planned")),
        alias_of=ALIASES.get(row[0]),
    ) for row in _ROWS
)


CAPABILITY_DOMAINS = tuple(sorted({item.domain for item in CATALOGUE}))


def list_capabilities(
    *,
    include_aliases: bool = True,
    domain: str | None = None,
) -> tuple[Capability, ...]:
    """Return stable catalogue entries without implying they are enabled."""
    if domain is not None and (
        not isinstance(domain, str) or domain not in CAPABILITY_DOMAINS
    ):
        raise ValueError("Unknown capability domain")
    items = CATALOGUE if include_aliases else tuple(
        item for item in CATALOGUE if item.alias_of is None
    )
    if domain is not None:
        items = tuple(item for item in items if item.domain == domain)
    return items


def format_capability_catalogue(
    *,
    include_aliases: bool = True,
    domain: str | None = None,
    max_chars: int = 3_800,
) -> str:
    """Render a bounded Persian catalogue with explicit non-authorization semantics."""
    if (
        isinstance(max_chars, bool)
        or not isinstance(max_chars, int)
        or not 500 <= max_chars <= 3_800
    ):
        raise ValueError("Capability catalogue output limit is invalid")
    items = list_capabilities(include_aliases=include_aliases, domain=domain)
    domain_label = f"دامنه: {domain}" if domain is not None else "دامنه: همه"
    lines = [
        "فهرست قابلیت‌های درخواستی MR_SIAVASH_EL_AI",
        domain_label,
        "وضعیت هر مورد جداگانه مشخص شده است؛ قابلیت‌های برنامه‌ریزی‌شده هنوز فعال نیستند.",
        f"تعداد موارد: {len(items)}",
        "این رجیستری وضعیت پیاده‌سازی را نشان می‌دهد؛ مجوز ابزار یا امکان اجرای عملیات نیست.",
        "",
    ]
    for item in items:
        suffix = f" (جایگزین #{item.alias_of})" if item.alias_of else ""
        status_label = {
            "implemented": "فعال",
            "configured": "نیازمند پیکربندی",
            "partial": "نسخهٔ اولیه",
            "planned": "برنامه‌ریزی‌شده",
        }[item.status]
        lines.append(f"{item.id}. {item.title}{suffix} — {status_label}")
    lines.extend([
        "",
        "برای تأیید وضعیت اجرایی، آزمون و مستندات همان قابلیت ملاک است.",
        "اجرای ابزارها فقط از مسیر مجوزها و سیاست‌های مستقل HUB انجام می‌شود.",
    ])
    output = "\n".join(lines)
    if len(output) <= max_chars:
        return output

    notice = "(ادامهٔ فهرست به‌دلیل محدودیت طول نمایش داده نشد.)"
    visible = list(lines)
    while visible and len("\n".join(visible)) + 1 + len(notice) > max_chars:
        visible.pop()
    return "\n".join([*visible, notice])
