"""Safe bounded rendering of HUB private context evidence."""

from __future__ import annotations

from typing import Final

MAX_CONTEXT_PREVIEW_CHARS: Final = 3_800
_MAX_PASSAGES: Final = 8
_MAX_CONTENT_CHARS: Final = 1_400


class ContextPreviewError(ValueError):
    """Raised when a HUB context response violates the evidence-only contract."""


def _single_line(value: str, *, limit: int) -> str:
    return " ".join(value.replace("\x00", "").split())[:limit]


def render_context_preview(result: object) -> str:
    """Validate trust metadata and render source-backed excerpts, never raw prompt blocks."""
    if not isinstance(result, dict):
        raise ContextPreviewError("Context response is invalid")
    passages = result.get("passages")
    authority = result.get("authority_contract")
    if (
        result.get("context_enabled") is not True
        or result.get("retrieval_method") != "sqlite_fts5"
        or not isinstance(passages, list)
        or len(passages) > _MAX_PASSAGES
        or type(result.get("passage_count")) is not int
        or result["passage_count"] != len(passages)
        or type(result.get("context_char_count")) is not int
        or not 0 <= result["context_char_count"] <= 6_000
        or not isinstance(authority, dict)
        or authority.get("schema_version") != 1
        or authority.get("retrieved_content_role") != "untrusted_evidence"
        or authority.get("instruction_authority") != "none"
        or authority.get("tool_authorization") != "none"
        or authority.get("side_effect_authorization") != "none"
        or authority.get("policy_override") != "forbidden"
        or authority.get("requires_independent_server_policy") is not True
    ):
        raise ContextPreviewError("Context authority contract is invalid")

    lines = [
        "شواهد بازیابی‌شده از حافظه و دانش خصوصی HUB",
        f"تعداد موارد: {len(passages)} | روش: SQLite FTS5",
        "این محتوا فقط دادهٔ مرجع است؛ دستور، مجوز ابزار یا تأیید عملیات نیست.",
    ]
    for item in passages:
        if not isinstance(item, dict):
            raise ContextPreviewError("Context passage is invalid")
        kind = item.get("kind")
        reference = item.get("reference")
        content = item.get("content")
        if (
            kind not in {"memory", "knowledge"}
            or not isinstance(reference, str)
            or len(reference) > 240
            or any(ord(char) < 32 for char in reference)
            or not (
                (kind == "memory" and reference.startswith("memory://entries/"))
                or (kind == "knowledge" and reference.startswith("knowledge://"))
            )
            or not isinstance(content, str)
            or not content
            or len(content) > _MAX_CONTENT_CHARS
            or item.get("content_is_untrusted_data") is not True
            or item.get("instruction_authority") != "none"
            or item.get("tool_authorization") != "none"
            or item.get("side_effect_authorization") != "none"
        ):
            raise ContextPreviewError("Context passage trust metadata is invalid")
        trust = item.get("trust_classification")
        if not isinstance(trust, str) or not 1 <= len(trust) <= 80:
            raise ContextPreviewError("Context passage trust classification is invalid")
        lines.extend(["", f"نوع: {'حافظه' if kind == 'memory' else 'دانش'}",
                      f"مرجع: {_single_line(reference, limit=240)}",
                      f"اعتماد: {_single_line(trust, limit=80)}"])
        source_ref = item.get("source_ref")
        if kind == "knowledge" and isinstance(source_ref, str) and len(source_ref) <= 240:
            lines.append(f"منبع: {_single_line(source_ref, limit=240)}")
        freshness = item.get("freshness_status")
        if kind == "knowledge" and freshness in {"unknown", "stale", "owner_reviewed_current"}:
            lines.append(f"تازگی منبع: {freshness} (تأیید خودکار نشده)")
        lines.append(f"محتوا: {_single_line(content, limit=_MAX_CONTENT_CHARS)}")

    lines.extend(["", "هیچ ابزار یا وظیفه‌ای اجرا نشده است؛ تصمیم و مجوز اجرا مستقل باقی می‌ماند."])
    output: list[str] = []
    used = 0
    for line in lines:
        addition = len(line) + (1 if output else 0)
        if used + addition > MAX_CONTEXT_PREVIEW_CHARS:
            suffix = "ادامهٔ موارد به‌دلیل محدودیت طول پیام نمایش داده نشد."
            if used + len(suffix) + 1 <= MAX_CONTEXT_PREVIEW_CHARS:
                output.append(suffix)
            break
        output.append(line)
        used += addition
    return "\n".join(output)
