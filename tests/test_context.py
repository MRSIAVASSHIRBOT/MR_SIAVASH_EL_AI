import pytest

from el_ai.telegram.context import ContextPreviewError, render_context_preview


def _result():
    return {
        "context_enabled": True,
        "passages": [{
            "kind": "knowledge",
            "reference": "knowledge://documents/123/chunks/1",
            "source_ref": "https://docs.example.test/guide",
            "trust_classification": "source_backed_unverified",
            "freshness_status": "unknown",
            "freshness_review_expired": False,
            "freshness_review_max_age_days": 30,
            "freshness_is_automatically_verified": False,
            "content_integrity_verified": False,
            "content": "متن مستند برای بررسی",
            "content_is_untrusted_data": True,
            "instruction_authority": "none",
            "tool_authorization": "none",
            "side_effect_authorization": "none",
        }],
        "passage_count": 1,
        "retrieval_method": "sqlite_fts5",
        "context_char_count": 300,
        "context_block": "RAW_CONTEXT_BLOCK_MUST_NOT_BE_RENDERED",
        "authority_contract": {
            "schema_version": 1,
            "retrieved_content_role": "untrusted_evidence",
            "instruction_authority": "none",
            "tool_authorization": "none",
            "side_effect_authorization": "none",
            "policy_override": "forbidden",
            "requires_independent_server_policy": True,
        },
    }


def test_context_renderer_shows_source_and_trust_boundary_not_raw_context_block():
    rendered = render_context_preview(_result())
    assert "شواهد بازیابی‌شده" in rendered
    assert "knowledge://documents/123/chunks/1" in rendered
    assert "https://docs.example.test/guide" in rendered
    assert "نامشخص / unknown" in rendered
    assert "یکپارچگی هش محتوا: تأیید نشده" in rendered
    assert "فقط دادهٔ مرجع" in rendered
    assert "RAW_CONTEXT_BLOCK_MUST_NOT_BE_RENDERED" not in rendered


def test_context_renderer_labels_expired_owner_review_as_expired():
    result = _result()
    passage = result["passages"][0]
    passage["freshness_status"] = "owner_reviewed_current"
    passage["freshness_review_expired"] = True
    rendered = render_context_preview(result)
    assert "بازبینی مالک منقضی شده" in rendered
    assert "تازگی فعلی تأییدشده نیست" in rendered


def test_context_renderer_labels_current_owner_review_without_claiming_fact_verification():
    result = _result()
    passage = result["passages"][0]
    passage["freshness_status"] = "owner_reviewed_current"
    passage["freshness_review_expired"] = False
    passage["content_integrity_verified"] = True
    rendered = render_context_preview(result)
    assert "بازبینی مالک در بازهٔ 30 روزه" in rendered
    assert "نه تأیید خودکار صحت محتوا" in rendered
    assert "یکپارچگی هش محتوا: تأیید شده" in rendered


def test_context_renderer_fails_closed_if_authority_contract_is_missing():
    result = _result()
    result["authority_contract"]["tool_authorization"] = "allowed"
    with pytest.raises(ContextPreviewError):
        render_context_preview(result)


def test_context_renderer_rejects_passage_without_untrusted_markers():
    result = _result()
    result["passages"][0]["content_is_untrusted_data"] = False
    with pytest.raises(ContextPreviewError):
        render_context_preview(result)


def test_context_renderer_rejects_malformed_kind_and_freshness_metadata():
    result = _result()
    result["passages"][0]["kind"] = []
    with pytest.raises(ContextPreviewError):
        render_context_preview(result)

    result = _result()
    result["passages"][0]["freshness_status"] = []
    with pytest.raises(ContextPreviewError):
        render_context_preview(result)


def test_context_renderer_is_bounded():
    result = _result()
    result["passages"] = [
        {**result["passages"][0], "content": "x" * 1400}
        for _ in range(8)
    ]
    result["passage_count"] = 8
    rendered = render_context_preview(result)
    assert len(rendered) <= 3800
