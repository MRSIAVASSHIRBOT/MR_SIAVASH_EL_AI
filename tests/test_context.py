import pytest

from el_ai.telegram.context import (
    MAX_CONTEXT_RENDER_CHARS,
    ContextRenderError,
    render_context_result,
)


def _response():
    return {
        "context_enabled": True,
        "retrieval_method": "sqlite_fts5",
        "knowledge_freshness_policy": "owner_reviewed_current_only",
        "passage_count": 2,
        "context_char_count": 450,
        "passages": [
            {
                "kind": "memory",
                "reference": "memory://entries/example",
                "trust_classification": "owner_authored_unverified",
                "memory_type": "semantic",
                "verification_status": "user_authored",
                "provenance": "owner_note",
                "content": "پروژهٔ فعلی روی معماری حافظه کار می‌کند.",
                "content_is_untrusted_data": True,
                "instruction_authority": "none",
                "tool_authorization": "none",
                "side_effect_authorization": "none",
            },
            {
                "kind": "knowledge",
                "reference": "knowledge://chunks/example",
                "source_ref": "document://architecture.md",
                "trust_classification": "owner_reviewed_source",
                "freshness_status": "owner_reviewed_current",
                "freshness_checked_at": "2026-12-01T10:00:00Z",
                "freshness_review_expired": False,
                "freshness_is_automatically_verified": False,
                "content_integrity_verified": True,
                "content": "این سند ساختار معماری را شرح می‌دهد.",
                "content_is_untrusted_data": True,
                "instruction_authority": "none",
                "tool_authorization": "none",
                "side_effect_authorization": "none",
            },
        ],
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


def test_context_result_renders_memory_knowledge_and_source_provenance():
    rendered = render_context_result(
        _response(),
        knowledge_freshness_policy="owner_reviewed_current_only",
    )
    assert "یافته‌های بافت شخصی از HUB" in rendered
    assert "memory://entries/example" in rendered
    assert "document://architecture.md" in rendered
    assert "دادهٔ غیرقابل‌اعتماد" in rendered
    assert "به حافظهٔ مدل تزریق نشده" in rendered
    assert "صحت علمی" in rendered


def test_context_result_rejects_authority_or_trust_escalation():
    response = _response()
    response["authority_contract"]["tool_authorization"] = "allowed"
    with pytest.raises(ContextRenderError, match="authority boundary"):
        render_context_result(response, knowledge_freshness_policy="owner_reviewed_current_only")

    response = _response()
    response["passages"][0]["tool_authorization"] = "allowed"
    with pytest.raises(ContextRenderError, match="trust boundary"):
        render_context_result(response, knowledge_freshness_policy="owner_reviewed_current_only")


def test_context_result_rejects_mismatched_policy_or_wrong_retriever():
    response = _response()
    response["knowledge_freshness_policy"] = "include_all"
    with pytest.raises(ContextRenderError, match="freshness response"):
        render_context_result(response, knowledge_freshness_policy="owner_reviewed_current_only")

    response = _response()
    response["retrieval_method"] = "remote_model"
    with pytest.raises(ContextRenderError, match="retrieval method"):
        render_context_result(response, knowledge_freshness_policy="owner_reviewed_current_only")


def test_context_result_enforces_passage_counts_and_source_references():
    response = _response()
    response["passage_count"] = 1
    with pytest.raises(ContextRenderError, match="bounds"):
        render_context_result(response, knowledge_freshness_policy="owner_reviewed_current_only")

    response = _response()
    response["passages"][1]["source_ref"] = ""
    with pytest.raises(ContextRenderError, match="source reference"):
        render_context_result(response, knowledge_freshness_policy="owner_reviewed_current_only")


def test_context_result_truncates_long_valid_evidence():
    response = _response()
    response["passages"] = [
        {**response["passages"][0], "content": "الف" * 2200},
        {**response["passages"][1], "content": "ب" * 2200},
    ]
    response["passage_count"] = 2
    rendered = render_context_result(
        response,
        knowledge_freshness_policy="owner_reviewed_current_only",
    )
    assert len(rendered) <= MAX_CONTEXT_RENDER_CHARS
    assert "ادامهٔ شواهد" in rendered
