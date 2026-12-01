from __future__ import annotations

import pytest

from el_ai.telegram.inline import build_inline_results


def test_empty_inline_query_returns_a_persian_help_article():
    results = build_inline_results("   ")
    assert len(results) == 1
    assert results[0]["type"] == "article"
    assert results[0]["id"] == "inline-help"
    assert "message_text" in results[0]["input_message_content"]


def test_inline_query_returns_plain_and_quoted_text_articles():
    results = build_inline_results("  سلام دنیا  ")
    assert len(results) == 2
    assert results[0]["input_message_content"]["message_text"] == "سلام دنیا"
    assert results[1]["input_message_content"]["message_text"] == "«سلام دنیا»"
    assert results[0]["id"] != results[1]["id"]


@pytest.mark.parametrize("query", [None, "x" * 257, "bad\x00query", "bad\x7fquery"])
def test_inline_query_rejects_malformed_or_oversized_text(query):
    with pytest.raises(ValueError):
        build_inline_results(query)


def test_inline_result_ids_are_stable_for_the_same_query():
    assert build_inline_results("repeat") == build_inline_results("repeat")
