import json
import os
from datetime import date, datetime, time as datetime_time, timezone
from pathlib import Path

import pytest

from el_ai.telegram.trivia import (
    OPTIONS,
    TRIVIA_QUESTIONS,
    TriviaError,
    TriviaStore,
    handle_trivia_command,
    normalize_option,
    question_for_day,
)


def _timestamp(day: date) -> int:
    return int(datetime.combine(day, datetime_time(12, 0), tzinfo=timezone.utc).timestamp())


def test_question_bank_has_four_options_and_valid_answers():
    assert len(TRIVIA_QUESTIONS) >= 15
    assert len({question.question_id for question in TRIVIA_QUESTIONS}) == len(TRIVIA_QUESTIONS)
    for question in TRIVIA_QUESTIONS:
        assert len(question.options) == 4
        assert question.correct_option in OPTIONS
        assert question.prompt
        assert question.explanation


def test_question_is_deterministic_for_a_utc_date():
    day = date(2026, 11, 29)
    assert question_for_day(day) == question_for_day(day)
    assert question_for_day(day) in TRIVIA_QUESTIONS
    assert question_for_day(date(2026, 11, 30)) in TRIVIA_QUESTIONS


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("A", "A"),
        ("b", "B"),
        ("C", "C"),
        ("d", "D"),
        ("1", "A"),
        ("۲", "B"),
        ("٣", "C"),
        ("۴", "D"),
    ],
)
def test_answer_aliases(value: str, expected: str):
    assert normalize_option(value) == expected


def test_invalid_answer_alias_is_rejected():
    for value in ("", "E", "5", "AB", "✅"):
        with pytest.raises(ValueError):
            normalize_option(value)


def test_private_daily_attempt_persists_and_isolated_per_user(tmp_path: Path):
    path = tmp_path / "private" / "trivia.json"
    store = TriviaStore(path)
    day = date(2026, 11, 29)
    attempt = store.get_or_start(123, now=_timestamp(day))
    assert path.exists()
    if os.name == "posix":
        assert path.stat().st_mode & 0o777 == 0o600

    reloaded = TriviaStore(path)
    assert reloaded.load() == (attempt,)
    assert reloaded.get_or_start(123, now=_timestamp(day)) == attempt
    assert reloaded.get_or_start(456, now=_timestamp(day)).telegram_user_id == 456
    assert reloaded.list_for_user(456)[0].selected_option is None


def test_answer_is_recorded_once_and_reveals_explanation(tmp_path: Path):
    store = TriviaStore(tmp_path / "trivia.json")
    day = date(2026, 11, 29)
    now = _timestamp(day)
    question = question_for_day(day)
    attempt, correct = store.answer(123, question.correct_option, now=now)
    assert correct is True
    assert attempt.is_correct is True
    assert attempt.selected_option == question.correct_option
    with pytest.raises(ValueError, match="already been answered"):
        store.answer(123, "A", now=now)


def test_wrong_answer_is_stored_and_cannot_be_retried(tmp_path: Path):
    store = TriviaStore(tmp_path / "trivia.json")
    day = date(2026, 11, 29)
    now = _timestamp(day)
    question = question_for_day(day)
    wrong = next(option for option in OPTIONS if option != question.correct_option)
    attempt, correct = store.answer(123, wrong, now=now)
    assert correct is False
    assert attempt.is_correct is False
    with pytest.raises(ValueError, match="already been answered"):
        store.answer(123, question.correct_option, now=now)


def test_new_day_starts_a_new_daily_question_attempt(tmp_path: Path):
    store = TriviaStore(tmp_path / "trivia.json")
    first = store.get_or_start(123, now=_timestamp(date(2026, 11, 29)))
    next_day = store.get_or_start(123, now=_timestamp(date(2026, 11, 30)))
    assert next_day.game_date == date(2026, 11, 30)
    assert next_day.selected_option is None
    assert len(store.list_for_user(123)) == 1
    assert first.game_date != next_day.game_date


def test_command_flow_displays_question_and_records_answer(tmp_path: Path):
    store = TriviaStore(tmp_path / "trivia.json")
    now = _timestamp(date(2026, 11, 29))
    prompt = handle_trivia_command(store, 123, "/trivia", now=now)
    assert "Trivia روزانه" in prompt
    assert "برای ثبت پاسخ" in prompt
    question = question_for_day(date(2026, 11, 29))
    answer = handle_trivia_command(
        store,
        123,
        f"/trivia {question.correct_option}",
        now=now,
    )
    assert "پاسخ درست بود" in answer
    assert question.explanation in answer


def test_command_rejects_invalid_answers_without_consuming_attempt(tmp_path: Path):
    store = TriviaStore(tmp_path / "trivia.json")
    now = _timestamp(date(2026, 11, 29))
    response = handle_trivia_command(store, 123, "/trivia E", now=now)
    assert "پاسخ نامعتبر" in response
    assert store.get_or_start(123, now=now).selected_option is None


def test_corrupt_trivia_state_fails_closed(tmp_path: Path):
    path = tmp_path / "trivia.json"
    path.write_text(json.dumps({"version": True, "attempts": []}), encoding="utf-8")
    with pytest.raises(TriviaError):
        TriviaStore(path).load()


def test_answer_timestamp_must_match_the_recorded_utc_game_date(tmp_path: Path):
    path = tmp_path / "trivia.json"
    store = TriviaStore(path)
    day = date(2026, 11, 29)
    now = _timestamp(day)
    question = question_for_day(day)
    store.answer(123, question.correct_option, now=now)

    payload = json.loads(path.read_text(encoding="utf-8"))
    payload["attempts"][0]["answered_at"] = _timestamp(date(2026, 11, 30))
    path.write_text(json.dumps(payload), encoding="utf-8")

    with pytest.raises(TriviaError, match="answer time"):
        TriviaStore(path).load()
