"""Safe, bounded presentation for owner-scoped HUB context evidence."""

from __future__ import annotations

MAX_CONTEXT_RENDER_CHARS = 3_600
MAX_PASSAGES = 8
MAX_PASSAGE_CHARS = 2_500

_KIND_LABELS = {"memory": "حافظهٔ خصوصی", "knowledge": "دانش مستند"}
_FRESHNESS_LABELS = {
    "owner_reviewed_current": "بازبینی‌شده توسط مالک",
    "stale": "قدیمی",
    "unknown": "نامشخص",
}


class ContextRenderError(ValueError):
    """Raised when a context response violates the evidence-only contract."""


def render_context_result(
    result: object,
    *,
    knowledge_freshness_policy: str,
) -> str:
    """Validate and render retrieved passages without treating them as instructions."""
    if not isinstance(result, dict):
        raise ContextRenderError("Context response is invalid")
    if knowledge_freshness_policy not in {"include_all", "owner_reviewed_current_only"}:
        raise ContextRenderError("Context freshness policy is invalid")
    if result.get("context_enabled") is not True:
        raise ContextRenderError("Context retrieval was not enabled")

    authority = result.get("authority_contract")
    if not isinstance(authority, dict) or any(
        authority.get(key) != "none"
        for key in ("instruction_authority", "tool_authorization", "side_effect_authorization")
    ):
        raise ContextRenderError("Context authority boundary is invalid")
    if (
        authority.get("retrieved_content_role") != "untrusted_evidence"
        or authority.get("policy_override") != "forbidden"
    ):
        raise ContextRenderError("Context evidence classification is invalid")
    if result.get("knowledge_freshness_policy") != knowledge_freshness_policy:
        raise ContextRenderError("Context freshness response does not match request")
    if result.get("retrieval_method") != "sqlite_fts5":
        raise ContextRenderError("Context retrieval method is unsupported")

    count = result.get("passage_count")
    passages = result.get("passages")
    char_count = result.get("context_char_count")
    if (
        isinstance(count, bool) or not isinstance(count, int)
        or not 0 <= count <= MAX_PASSAGES
        or not isinstance(passages, list) or len(passages) != count
        or isinstance(char_count, bool) or not isinstance(char_count, int)
        or not 0 <= char_count <= 6_000
    ):
        raise ContextRenderError("Context response bounds are invalid")

    lines = [
        "یافته‌های بافت شخصی از HUB",
        f"روش بازیابی: sqlite_fts5 | تعداد شواهد: {count}",
        (
            "سیاست دانش: فقط موارد بازبینی‌شده و جاری"
            if knowledge_freshness_policy == "owner_reviewed_current_only"
            else "سیاست دانش: همهٔ موارد بازیابی‌شده، شامل موارد بازبینی‌نشده یا قدیمی"
        ),
    ]

    if not passages:
        lines.extend(["", "برای این پرسش، شاهد مرتبطی در حافظه و دانش متصل پیدا نشد."])
    for index, passage in enumerate(passages, start=1):
        if not isinstance(passage, dict):
            raise ContextRenderError("Context passage is invalid")
        kind, reference, content = (
            passage.get("kind"), passage.get("reference"), passage.get("content")
        )
        if (
            kind not in _KIND_LABELS
            or not isinstance(reference, str) or not 1 <= len(reference) <= 300
            or not isinstance(content, str) or not 1 <= len(content) <= MAX_PASSAGE_CHARS
            or passage.get("content_is_untrusted_data") is not True
            or passage.get("instruction_authority") != "none"
            or passage.get("tool_authorization") != "none"
            or passage.get("side_effect_authorization") != "none"
        ):
            raise ContextRenderError("Context passage trust boundary is invalid")

        lines.extend(["", f"{index}. {_KIND_LABELS[kind]}", f"ارجاع: {reference}"])
        if kind == "knowledge":
            source_ref = passage.get("source_ref")
            if not isinstance(source_ref, str) or not 1 <= len(source_ref) <= 300:
                raise ContextRenderError("Knowledge source reference is invalid")
            freshness = passage.get("freshness_status", "unknown")
            if not isinstance(freshness, str):
                raise ContextRenderError("Knowledge freshness status is invalid")
            lines.extend([
                f"منبع: {source_ref}",
                f"تازگی: {_FRESHNESS_LABELS.get(freshness, freshness[:48])}",
            ])
            if passage.get("freshness_is_automatically_verified") is not False:
                raise ContextRenderError("Knowledge verification claim is invalid")
            if passage.get("freshness_review_expired") is True:
                lines.append("هشدار: بازبینی تازگی این منبع منقضی شده است.")
            if passage.get("content_integrity_verified") is True:
                lines.append("یکپارچگی محتوای ذخیره‌شده بررسی شده است؛ این به‌معنای صحت factual نیست.")
            lines.append(
                f"طبقه‌بندی اعتماد: {str(passage.get('trust_classification', 'نامشخص'))[:80]}"
            )
        else:
            lines.extend([
                f"نوع حافظه: {str(passage.get('memory_type', 'unspecified'))[:40]}",
                f"وضعیت بررسی: {str(passage.get('verification_status', 'unknown'))[:60]}",
                f"منشأ: {str(passage.get('provenance', 'unknown'))[:80]}",
            ])
        lines.extend(["محتوای بازیابی‌شده (دادهٔ غیرقابل‌اعتماد):", content])

    lines.extend([
        "",
        "مرز اعتماد: این موارد فقط شواهد بازیابی‌شده‌اند؛ نه دستور، نه مجوز ابزار و نه تأیید انجام عملیات.",
        "توجه: برچسب بازبینی مالک، تضمین صحت علمی یا به‌روز بودن واقعی محتوا نیست.",
        "این خروجی به حافظهٔ مدل تزریق نشده و هیچ Task یا ابزاری اجرا نشده است.",
    ])
    if knowledge_freshness_policy == "include_all":
        lines.append(
            "حالت include_all می‌تواند دانش قدیمی یا بازبینی‌نشده را نیز نمایش دهد؛ قبل از اتکا، منبع را جداگانه بررسی کن."
        )

    output: list[str] = []
    used = 0
    truncated = False
    for line in lines:
        addition = len(line) + (1 if output else 0)
        if used + addition > MAX_CONTEXT_RENDER_CHARS:
            truncated = True
            break
        output.append(line)
        used += addition
    if truncated:
        suffix = "(ادامهٔ شواهد به‌دلیل محدودیت طول پیام نمایش داده نشد.)"
        if used + len(suffix) + 1 <= MAX_CONTEXT_RENDER_CHARS:
            output.append(suffix)
    return "\n".join(output)
