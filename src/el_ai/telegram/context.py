"""Safe bounded rendering of HUB private context evidence."""

from __future__ import annotations

from typing import Final

MAX_CONTEXT_PREVIEW_CHARS: Final = 3_800
_MAX_PASSAGES: Final = 8
_MAX_CONTENT_CHARS: Final = 1_400
_ALLOWED_FRESHNESS: Final = {"unknown", "stale", "owner_reviewed_current"}
_ALLOWED_MEMORY_TYPES: Final = {"unspecified", "episodic", "semantic", "procedural"}


class ContextPreviewError(ValueError):
    """Raised when a HUB context response violates the evidence-only contract."""


def _single_line(value: str, *, limit: int) -> str:
    return " ".join(value.replace("\x00", "").split())[:limit]


def _bounded_label(value: object, *, limit: int = 80) -> str:
    if not isinstance(value, str) or not 1 <= len(value.strip()) <= limit:
        raise ContextPreviewError("Context metadata label is invalid")
    return _single_line(value, limit=limit)


def render_context_preview(result: object) -> str:
    """Validate trust and freshness metadata, then render excerpts without raw context."""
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
        or type(authority.get("schema_version")) is not int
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
        if not isinstance(kind, str) or kind not in {"memory", "knowledge"}:
            raise ContextPreviewError("Context passage kind is invalid")
        reference = item.get("reference")
        content = item.get("content")
        expected_prefix = "memory://entries/" if kind == "memory" else "knowledge://"
        if (
            not isinstance(reference, str)
            or not 1 <= len(reference) <= 240
            or any(ord(char) < 32 or ord(char) == 127 for char in reference)
            or not reference.startswith(expected_prefix)
            or not isinstance(content, str)
            or not 1 <= len(content) <= _MAX_CONTENT_CHARS
            or item.get("content_is_untrusted_data") is not True
            or item.get("instruction_authority") != "none"
            or item.get("tool_authorization") != "none"
            or item.get("side_effect_authorization") != "none"
        ):
            raise ContextPreviewError("Context passage trust metadata is invalid")

        trust = _bounded_label(item.get("trust_classification"))
        lines.extend([
            "",
            f"نوع: {'حافظه' if kind == 'memory' else 'دانش'}",
            f"مرجع: {_single_line(reference, limit=240)}",
            f"اعتماد: {trust}",
        ])

        if kind == "memory":
            memory_type = item.get("memory_type", "unspecified")
            if not isinstance(memory_type, str) or memory_type not in _ALLOWED_MEMORY_TYPES:
                raise ContextPreviewError("Memory type metadata is invalid")
            provenance = _bounded_label(
                item.get("provenance", "unknown"), limit=300
            )
            verification = _bounded_label(
                item.get("verification_status", "unknown"), limit=80
            )
            lines.extend([
                f"نوع حافظه: {memory_type}",
                f"منشأ: {provenance}",
                f"وضعیت بررسی: {verification}",
            ])
        else:
            source_ref = item.get("source_ref")
            if (
                not isinstance(source_ref, str)
                or not 1 <= len(source_ref) <= 240
                or any(ord(char) < 32 or ord(char) == 127 for char in source_ref)
            ):
                raise ContextPreviewError("Knowledge source reference is invalid")
            freshness = item.get("freshness_status")
            review_expired = item.get("freshness_review_expired")
            auto_verified = item.get("freshness_is_automatically_verified")
            max_age = item.get("freshness_review_max_age_days")
            if (
                not isinstance(freshness, str)
                or freshness not in _ALLOWED_FRESHNESS
                or type(review_expired) is not bool
                or auto_verified is not False
                or type(max_age) is not int
                or not 1 <= max_age <= 365
                or (review_expired and freshness != "owner_reviewed_current")
            ):
                raise ContextPreviewError("Knowledge freshness metadata is invalid")
            lines.append(f"منبع: {_single_line(source_ref, limit=240)}")
            if freshness == "owner_reviewed_current" and review_expired:
                freshness_label = (
                    f"بازبینی مالک منقضی شده (حد مجاز {max_age} روز؛ تازگی فعلی تأییدشده نیست)"
                )
            elif freshness == "owner_reviewed_current":
                freshness_label = (
                    f"بازبینی مالک در بازهٔ {max_age} روزه (نه تأیید خودکار صحت محتوا)"
                )
            elif freshness == "stale":
                freshness_label = "قدیمی / stale"
            else:
                freshness_label = "نامشخص / unknown"
            lines.append(f"وضعیت تازگی: {freshness_label}")
            integrity = item.get("content_integrity_verified")
            if type(integrity) is not bool:
                raise ContextPreviewError("Knowledge integrity metadata is invalid")
            lines.append(
                "یکپارچگی هش محتوا: تأیید شده" if integrity
                else "یکپارچگی هش محتوا: تأیید نشده"
            )

        lines.append(f"محتوا: {_single_line(content, limit=_MAX_CONTENT_CHARS)}")

    lines.extend([
        "",
        "هیچ ابزار یا وظیفه‌ای اجرا نشده است؛ تصمیم و مجوز اجرا مستقل باقی می‌ماند.",
    ])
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
