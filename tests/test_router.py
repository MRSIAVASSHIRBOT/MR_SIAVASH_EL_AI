from el_ai.capabilities import CATALOGUE, format_capability_catalogue, list_capabilities
from el_ai.telegram.access import AccessController
from el_ai.telegram.router import MessageRouter


def _message(text: str, user_id: int = 123, chat_type: str = "private") -> dict:
    return {"text": text, "from": {"id": user_id}, "chat": {"id": 900, "type": chat_type}}


def test_owner_commands_are_separated_from_public_commands():
    router = MessageRouter(AccessController(frozenset({123}), public_enabled=True, rate_limit=20))
    assert "دسترسی مالک" in router.route(_message("/owner"))
    assert router.route(_message("/owner", user_id=456)) is None
    assert "/owner" not in router.route(_message("/help", user_id=456))


def test_group_messages_are_rejected():
    router = MessageRouter(AccessController(frozenset({123}), public_enabled=True, rate_limit=20))
    assert router.route(_message("/start", chat_type="group")) is None


def test_hub_execution_is_not_claimed_as_available():
    router = MessageRouter(AccessController(frozenset({123}), public_enabled=False, rate_limit=20))
    assert "برای پرسش از دانش عمومی سایت" in router.route(_message("سلام"))


def test_empty_text_is_handled_without_crashing():
    router = MessageRouter(AccessController(frozenset({123}), public_enabled=False, rate_limit=20))
    assert "خالی" in router.route(_message("   "))


def test_pairing_identity_is_owner_only():
    router = MessageRouter(
        AccessController(frozenset({123}), public_enabled=True, rate_limit=20),
        client_id="00000000-0000-4000-8000-000000000001",
    )
    owner_info = router.route(_message("/pairinfo"))
    public_info = router.route(_message("/pairinfo", user_id=456))
    assert "Telegram ID: 123" in owner_info
    assert "00000000-0000-4000-8000-000000000001" in owner_info
    assert public_info is None


def test_help_documents_public_site_query_for_owner_and_public_user():
    router = MessageRouter(AccessController(frozenset({123}), public_enabled=True, rate_limit=20))
    owner_help = router.route(_message("/help"))
    assert "/site QUERY" in owner_help
    assert "/taskstatus TASK_ID" in owner_help
    assert "/tools" in owner_help
    assert "/taskresult TASK_ID" in owner_help
    assert "/taskcancel TASK_ID" in owner_help
    assert "/tasks [STATUS] [CURSOR]" in owner_help
    assert "/taskhistory TASK_ID" in owner_help
    assert "/taskplanwatch PLAN_ID" in owner_help
    assert "/taskplancancel PLAN_ID CONFIRM" in owner_help
    assert "/taskplanpause PLAN_ID" in owner_help
    assert "/taskplanresume PLAN_ID CONFIRM" in owner_help
    assert "/agentplan [local|remote] TYPE | GOAL" in owner_help
    assert "/videoproviders" in owner_help
    assert "/videoroute SECONDS ASPECT" in owner_help
    assert "/videohistory [CURSOR]" in owner_help
    assert "/videostatus GENERATION_ID" in owner_help
    assert "/videocancel GENERATION_ID" in owner_help
    assert "/health" in owner_help
    assert "/capabilities" in owner_help
    assert "/poll پرسش" in owner_help
    assert "/quiz پرسش" in owner_help
    assert "/irnid کد ملی" in owner_help
    assert "/wordle" in owner_help
    assert "/profile" in owner_help
    assert "/achievements" in owner_help
    assert "/leaderboard" in owner_help
    assert "/export" in owner_help
    assert "/analytics" in owner_help
    assert "/note TAGS | CONTENT" in owner_help
    assert "/notes [LIMIT]" in owner_help
    assert "/todo add [priority]" in owner_help
    assert "/todo list [all|queued|succeeded|cancelled]" in owner_help
    assert "/pomodoro start [دقیقه]" in owner_help
    assert "/pomodoro status" in owner_help
    assert "/pomodoro stop" in owner_help
    assert "/bookmark add TAG1,TAG2 | URL | [TITLE]" in owner_help
    assert "/bookmark list [TAG]" in owner_help
    assert "/bookmark search TEXT" in owner_help
    assert "/bookmark delete BOOKMARK_ID" in owner_help
    assert "/habit add NAME" in owner_help
    assert "/habit check NAME" in owner_help
    assert "/habit list" in owner_help
    assert "/habit stats NAME" in owner_help
    assert "/habit delete NAME" in owner_help
    assert "/habit timezone IANA" in owner_help
    assert "/remind WHEN | MESSAGE" in owner_help
    assert "/reminders" in owner_help
    assert "/draw توضیح تصویر" in owner_help
    public_help = router.route(_message("/help", user_id=456))
    assert "ارسال پرسش متنی" in public_help
    assert "/taskstatus" not in public_help
    assert "/tools" not in public_help
    assert "/taskplanpause" not in public_help
    assert "/taskplanresume" not in public_help
    assert "/tasks" not in public_help
    assert "/videohistory" not in public_help
    assert "/videoroute" not in public_help
    assert "/health" not in public_help
    assert "/poll پرسش" in public_help
    assert "/quiz پرسش" in public_help
    assert "/irnid کد ملی" in public_help
    assert "/wordle" in public_help
    assert "/profile" in public_help
    assert "/achievements" in public_help
    assert "/leaderboard" in public_help
    assert "/export" in public_help
    assert "/analytics" not in public_help
    assert "/note TAGS" not in public_help
    assert "/notes" not in public_help
    assert "/todo" not in public_help
    assert "/pomodoro" not in public_help
    assert "/bookmark" not in public_help
    assert "/habit" not in public_help
    assert "/remind" not in public_help
    assert "/reminders" not in public_help
    assert "/draw توضیح تصویر" in public_help


def test_capability_catalogue_is_complete_and_duplicates_are_aliases():
    assert len(CATALOGUE) == 58
    assert len({item.id for item in CATALOGUE}) == 58
    assert len(list_capabilities(include_aliases=False)) == 56
    assert {item.id: item.alias_of for item in CATALOGUE if item.alias_of} == {46: 13, 50: 14}
    assert sum(item.status == "implemented" for item in CATALOGUE) == 11
    assert next(item for item in CATALOGUE if item.id == 2).status == "configured"
    assert next(item for item in CATALOGUE if item.id == 7).status == "implemented"
    assert next(item for item in CATALOGUE if item.id == 48).status == "implemented"
    assert next(item for item in CATALOGUE if item.id == 22).status == "implemented"
    assert next(item for item in CATALOGUE if item.id == 24).status == "implemented"
    assert next(item for item in CATALOGUE if item.id == 25).status == "implemented"
    assert next(item for item in CATALOGUE if item.id == 26).status == "implemented"
    assert next(item for item in CATALOGUE if item.id == 37).status == "implemented"
    assert next(item for item in CATALOGUE if item.id == 32).status == "implemented"
    assert next(item for item in CATALOGUE if item.id == 33).status == "implemented"
    assert next(item for item in CATALOGUE if item.id == 34).status == "implemented"
    assert next(item for item in CATALOGUE if item.id == 35).status == "implemented"
    assert next(item for item in CATALOGUE if item.id == 51).status == "partial"
    assert next(item for item in CATALOGUE if item.id == 52).status == "partial"
    assert next(item for item in CATALOGUE if item.id == 21).status == "partial"
    assert next(item for item in CATALOGUE if item.id == 23).status == "partial"
    assert all(item.status == "planned" for item in CATALOGUE if item.id not in {2, 7, 21, 22, 23, 24, 25, 26, 32, 33, 34, 35, 37, 48, 51, 52})


def test_capability_catalogue_is_owner_aware_and_truthful():
    router = MessageRouter(AccessController(frozenset({123}), public_enabled=True, rate_limit=20))
    owner_view = router.route(_message("/capabilities"))
    public_view = router.route(_message("/capabilities", user_id=456))
    assert "تعداد موارد: 58" in owner_view
    assert "تعداد موارد: 56" in public_view
    assert "وضعیت هر مورد جداگانه مشخص شده" in owner_view
    assert "7. نظرسنجی و آزمون تلگرامی — فعال" in owner_view
    assert "48. اعتبارسنجی الگوریتمی کد ملی — فعال" in owner_view
    assert "22. یادداشت برچسب‌دار — فعال" in owner_view
    assert "24. تایمر پومودورو — فعال" in owner_view
    assert "25. پیگیری عادت‌ها — فعال" in owner_view
    assert "26. مدیریت نشانک‌ها — فعال" in owner_view
    assert "37. وردل فارسی — فعال" in owner_view
    assert "32. امتیاز و سطح — فعال" in owner_view
    assert "33. دستاوردها — فعال" in owner_view
    assert "34. زنجیره فعالیت روزانه — فعال" in owner_view
    assert "35. جدول رتبه‌بندی — فعال" in owner_view
    assert "51. داشبورد تحلیل استفاده — نسخهٔ اولیه" in owner_view
    assert "52. خروجی JSON — نسخهٔ اولیه" in owner_view
    assert "23. فهرست کارها و یادآورها — نسخهٔ اولیه" in owner_view
    assert "2. تولید تصویر با هوش مصنوعی — نیازمند پیکربندی" in owner_view
    assert "جایگزین #13" in owner_view
    assert "جایگزین #" not in public_view


def test_catalogue_formatter_is_stable():
    assert format_capability_catalogue().startswith("فهرست قابلیت‌های درخواستی")
