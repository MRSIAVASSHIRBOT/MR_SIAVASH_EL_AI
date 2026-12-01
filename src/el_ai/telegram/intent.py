"""Safe, bounded presentation for HUB's typed GPI/AWI intent preview."""

from __future__ import annotations

from typing import Final

from el_ai.telegram.task_plan import TaskPlanError, TaskPlanStore

MAX_INTENT_OUTPUT_CHARS: Final = 3_800

_STATUS_LABELS: Final = {
    "needs_clarification": "نیازمند شفاف‌سازی",
    "needs_research": "نیازمند پژوهش",
    "ready_for_review": "آمادهٔ بازبینی مالک، نه اجرای خودکار",
}
_COMPLEXITY_LABELS: Final = {"low": "کم", "moderate": "متوسط", "high": "زیاد"}
_RISK_LABELS: Final = {
    "low": "کم", "moderate": "متوسط", "high": "زیاد", "prohibited": "غیرمجاز"
}


class IntentPreviewError(ValueError):
    """Raised when a Hub intent preview violates its planning-only contract."""


def render_intent_preview(result: object, *, provider_mode: str) -> str:
    """Validate and render one ephemeral structured intent/goal preview."""
    if provider_mode not in {"local", "remote"} or not isinstance(result, dict):
        raise IntentPreviewError("Intent preview response is invalid")
    if (
        result.get("provider_mode") != provider_mode
        or result.get("execution_started") is not False
        or type(result.get("tasks_created")) is not int
        or result.get("tasks_created") != 0
    ):
        raise IntentPreviewError("Intent preview execution boundary is invalid")

    provider = result.get("provider")
    model = result.get("model")
    if (
        not isinstance(provider, str) or not 1 <= len(provider) <= 64
        or not isinstance(model, str) or not 1 <= len(model) <= 128
    ):
        raise IntentPreviewError("Intent preview provider metadata is invalid")

    steps = result.get("steps")
    contract = result.get("plan_contract")
    try:
        TaskPlanStore.validate_plan_contract_for_preview(contract, steps)
    except TaskPlanError as exc:
        raise IntentPreviewError("Intent preview plan contract is invalid") from exc

    assert isinstance(contract, dict)
    raw_steps = contract["steps"]
    assert isinstance(raw_steps, list)

    lines: list[str] = [
        "تحلیل ساختاریافتهٔ هدف",
        "مبنای تحلیل: قرارداد نسخه‌دار GPI/AWI از HUB",
        f"ارائه‌دهنده: {provider} | مدل: {model} | حالت: {provider_mode}",
        "",
        f"هدف: {contract['goal']}",
        f"قصد درک‌شده: {contract['intent']}",
        f"دامنه: {contract['scope'] or 'در قرارداد مشخص نشده'}",
        f"پیچیدگی برآوردی: {_COMPLEXITY_LABELS[contract['estimated_complexity']]}",
        f"وضعیت: {_STATUS_LABELS[contract['planning_status']]}",
        f"ریسک برآوردی: {_RISK_LABELS.get(contract['risk_class'], contract['risk_class'])} "
        "(این برآورد مجوز اجرا نیست)",
    ]

    def add_list(title: str, values: list[str]) -> None:
        if values:
            lines.append("")
            lines.append(f"{title}:")
            lines.extend(f"• {value}" for value in values)

    add_list("فرض‌ها", contract["assumptions"])
    add_list("محدودیت‌ها", contract["constraints"])
    add_list("وابستگی‌های اعلام‌شده", contract["dependencies"])
    add_list("قابلیت‌های موردنیاز، بدون تأیید دسترسی", contract["required_capabilities"])
    add_list("اطلاعات ناقص", contract["missing_information"])
    add_list("پرسش‌های شفاف‌سازی", contract["clarification_questions"])
    if contract["research_required"]:
        add_list("پرسش‌های پژوهشی", contract["research_questions"])

    add_list(
        "معیارهای پذیرش، هنوز ارزیابی‌نشده",
        [
            f"{item.criterion_id}: {item.statement}"
            for item in TaskPlanStore._validate_acceptance_criteria(
                contract["acceptance_criteria"], allow_empty=False
            )
        ],
    )
    lines.extend(["", "مراحل پیشنهادی:"])
    for item in raw_steps:
        assert isinstance(item, dict)
        line = f"• {item['step_id']}: {item['description']}"
        if item["depends_on"]:
            line += f" | پیش‌نیاز: {', '.join(item['depends_on'])}"
        line += f" | معیارها: {', '.join(item['verifies_criteria'])}"
        line += f" | بررسی: {item['verification']}"
        lines.append(line)

    add_list("روش‌های راستی‌آزمایی پیشنهادی", contract["verification_steps"])
    lines.extend([
        "",
        "حدود این پیش‌نمایش:",
        "• فقط تحلیل و برنامه‌ریزی است؛ هیچ Task یا ابزاری اجرا نشده است.",
        "• مجوزها بررسی نشده‌اند؛ داشتن قابلیت به‌معنای مجازبودن استفاده نیست.",
        "• رضایت، تأیید و اجرای مراحل به فرمان‌ها و کنترل‌های جداگانه نیاز دارد.",
        "• قرارداد فعلی فیلد مستقل «تحویل‌دادنی‌ها» ندارد؛ معیارها و مراحل جایگزین آن فرض نمی‌شوند.",
    ])
    if provider_mode == "remote":
        lines.append("حالت remote انتخاب شده است؛ ممکن است هزینهٔ ارائه‌دهنده اعمال شود.")

    output: list[str] = []
    used = 0
    truncated = False
    for line in lines:
        addition = len(line) + (1 if output else 0)
        if used + addition > MAX_INTENT_OUTPUT_CHARS:
            truncated = True
            break
        output.append(line)
        used += addition
    if truncated:
        suffix = "(ادامهٔ جزئیات به‌دلیل محدودیت طول پیام نمایش داده نشد.)"
        if used + len(suffix) + 1 <= MAX_INTENT_OUTPUT_CHARS:
            output.append(suffix)
    return "\n".join(output)
