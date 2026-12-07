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


def render_intent_preview(
    result: object, *, provider_mode: str, max_chars: int = MAX_INTENT_OUTPUT_CHARS
) -> str:
    """Validate and render one ephemeral structured intent/goal preview."""
    if isinstance(max_chars, bool) or not isinstance(max_chars, int) or not 500 <= max_chars <= MAX_INTENT_OUTPUT_CHARS:
        raise IntentPreviewError("Intent preview output limit is invalid")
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
        *(["حالت remote انتخاب شده است؛ ممکن است هزینهٔ ارائه‌دهنده اعمال شود."] if provider_mode == "remote" else []),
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
    output: list[str] = []
    used = 0
    truncated = False
    for line in lines:
        addition = len(line) + (1 if output else 0)
        if used + addition > max_chars:
            truncated = True
            break
        output.append(line)
        used += addition
    if truncated:
        suffix = "(ادامهٔ جزئیات به‌دلیل محدودیت طول پیام نمایش داده نشد.)"
        if used + len(suffix) + 1 <= max_chars:
            output.append(suffix)
    return "\n".join(output)


_GOAL_COMPLEXITY_LABELS: Final = {"low": "کم", "moderate": "متوسط", "high": "زیاد"}
_GOAL_REASON_LABELS: Final = {
    "goal_has_no_detected_action_or_research_signal": "خروجی یا اقدام مشخصی از متن تشخیص داده نشد",
    "general_information_request": "درخواست اطلاعات یا توضیح عمومی",
    "action_scope_not_specified": "دامنهٔ اقدام مشخص نشده است",
    "work_order_missing_information": "اطلاعات لازم هنوز ناقص است",
    "work_order_clarification_required": "پرسش شفاف‌سازی لازم است",
    "work_order_contains_unresolved_information": "فرض یا محدودیت حل‌نشده وجود دارد",
    "high_impact_scope_requires_review": "دامنهٔ اقدام حساس نیازمند بازبینی است",
    "work_order_explicit_research_requirement": "درخواست پژوهش صریح است",
    "freshness_or_external_evidence_signal": "نشانهٔ نیاز به اطلاعات تازه یا منبع بیرونی",
    "action_or_capability_signal": "نشانهٔ درخواست اقدام یا استفاده از قابلیت",
    "registered_tool_capability_assessment_needed": "بررسی قابلیت‌های ثبت‌شده لازم است",
    "visual_input_signal": "ورودی تصویری موردنیاز تشخیص داده شد",
    "audio_input_signal": "ورودی صوتی موردنیاز تشخیص داده شد",
}


def render_goal_preflight(result: object) -> str:
    """Validate and render deterministic advisory-only preflight output."""
    if not isinstance(result, dict):
        raise IntentPreviewError("Goal preflight response is invalid")
    expected_top = {
        "contract_version", "analysis", "planning_only",
        "execution_started", "tools_executed", "permissions_changed",
    }
    if (
        set(result) != expected_top
        or result.get("contract_version") != "telegram_goal_analysis.v1"
        or result.get("planning_only") is not True
        or result.get("execution_started") is not False
        or result.get("tools_executed") is not False
        or result.get("permissions_changed") is not False
    ):
        raise IntentPreviewError("Goal preflight execution boundary is invalid")
    analysis = result.get("analysis")
    expected_analysis = {
        "complexity", "complexity_score", "research_required", "tool_use_required",
        "clarification_recommended", "information_gaps", "reason_codes",
        "model_requirements", "analysis_source", "authorization_checked",
        "execution_started",
    }
    if not isinstance(analysis, dict) or set(analysis) != expected_analysis:
        raise IntentPreviewError("Goal preflight analysis schema is invalid")
    complexity = analysis.get("complexity")
    if (
        not isinstance(complexity, str)
        or complexity not in _GOAL_COMPLEXITY_LABELS
        or type(analysis.get("complexity_score")) is not int
        or not 0 <= analysis["complexity_score"] <= 100
        or analysis.get("analysis_source") != "deterministic_heuristic"
        or analysis.get("authorization_checked") is not False
        or analysis.get("execution_started") is not False
        or any(type(analysis.get(key)) is not bool for key in (
            "research_required", "tool_use_required", "clarification_recommended"
        ))
    ):
        raise IntentPreviewError("Goal preflight analysis metadata is invalid")
    for key in ("information_gaps", "reason_codes"):
        values = analysis.get(key)
        if (
            not isinstance(values, list)
            or len(values) > 12
            or any(not isinstance(item, str) or not 1 <= len(item) <= 100 for item in values)
        ):
            raise IntentPreviewError("Goal preflight analysis lists are invalid")
    requirements = analysis.get("model_requirements")
    if (
        not isinstance(requirements, dict)
        or set(requirements) != {
            "modalities", "tool_catalog_needed", "provider_selection_needed"
        }
    ):
        raise IntentPreviewError("Goal preflight model requirements are invalid")
    modalities = requirements.get("modalities")
    if (
        not isinstance(modalities, list)
        or not 1 <= len(modalities) <= 3
        or any(not isinstance(item, str) or item not in {"text", "vision", "audio"} for item in modalities)
        or len(modalities) != len(set(modalities))
        or type(requirements.get("tool_catalog_needed")) is not bool
        or type(requirements.get("provider_selection_needed")) is not bool
    ):
        raise IntentPreviewError("Goal preflight model requirements are invalid")

    lines = [
        "پیش‌بررسی قطعی هدف (الگوریتم راهنمای نسخهٔ ۱)",
        f"پیچیدگی ساختاری: {_GOAL_COMPLEXITY_LABELS[complexity]} | امتیاز: {analysis['complexity_score']}/100",
        "نیاز به پژوهش: " + ("بله" if analysis["research_required"] else "تشخیص داده نشد"),
        "نشانهٔ اقدام/ابزار: " + ("وجود دارد" if analysis["tool_use_required"] else "تشخیص داده نشد"),
        "نیاز به شفاف‌سازی: " + ("بله" if analysis["clarification_recommended"] else "تشخیص داده نشد"),
        "ورودی‌های موردنیاز: " + "، ".join(modalities),
        "بررسی کاتالوگ ابزار: " + ("لازم است" if requirements["tool_catalog_needed"] else "نشانه‌ای تشخیص داده نشد"),
    ]
    if analysis["information_gaps"]:
        lines.append("شکاف‌های اطلاعاتی: " + "، ".join(analysis["information_gaps"]))
    if analysis["reason_codes"]:
        reasons = [_GOAL_REASON_LABELS.get(code, code) for code in analysis["reason_codes"]]
        lines.append("دلایل: " + "؛ ".join(reasons))
    lines.extend([
        "این فقط یک heuristic قطعی و advisory است؛ ممکن است خطا کند و مجوز، سیاست یا تأیید اجرا محسوب نمی‌شود.",
        "پیش‌بررسی هیچ مدل، ابزار یا وظیفه‌ای را اجرا نمی‌کند و هیچ مجوزی را تغییر نمی‌دهد.",
    ])
    output = "\n".join(lines)
    if len(output) > 1_100:
        output = output[:1_070].rsplit("\n", 1)[0] + "\n(ادامهٔ دلایل کوتاه شد.)"
    return output


def render_intent_review(preflight: object, plan: object, *, provider_mode: str) -> str:
    """Combine deterministic preflight and model plan into one bounded Telegram review."""
    preflight_text = render_goal_preflight(preflight)
    plan_budget = MAX_INTENT_OUTPUT_CHARS - len(preflight_text) - 2
    if plan_budget < 500:
        raise IntentPreviewError("Combined intent review output limit is invalid")
    plan_text = render_intent_preview(plan, provider_mode=provider_mode, max_chars=plan_budget)
    return preflight_text + "\n\n" + plan_text
