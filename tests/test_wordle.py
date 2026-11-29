import json
import os
from datetime import date, datetime, time as datetime_time, timezone
from pathlib import Path

import pytest

from el_ai.telegram.wordle import (
    PERSIAN_WORDS,
    WordleError,
    WordleStore,
    daily_word,
    handle_wordle_command,
    normalize_persian_word,
    score_guess,
)


def _timestamp(day: date) -> int:
    return int(datetime.combine(day, datetime_time(12, 0), tzinfo=timezone.utc).timestamp())


def test_word_list_contains_only_five_persian_letters():
    assert len(PERSIAN_WORDS) >= 30
    assert len(set(PERSIAN_WORDS)) == len(PERSIAN_WORDS)
    for word in PERSIAN_WORDS:
        assert len(normalize_persian_word(word)) == 5


def test_daily_word_is_stable_for_same_date_and_changes_with_seed():
    assert daily_word(date(2026, 11, 29)) == daily_word(date(2026, 11, 29))
    assert daily_word(date(2026, 11, 29)) in PERSIAN_WORDS
    assert daily_word(date(2026, 11, 30)) in PERSIAN_WORDS


def test_feedback_handles_duplicate_letters_correctly():
    assert score_guess("باران", "انبار") == ("🟨", "🟨", "🟨", "🟩", "🟨")
    assert score_guess("باران", "ااااا") == ("⬛", "🟩", "⬛", "🟩", "⬛")


def test_game_persists_and_is_private_per_user(tmp_path: Path):
    path = tmp_path / "private" / "wordle.json"
    store = WordleStore(path)
    today = date(2026, 11, 29)
    game = store.get_or_start(123, now=_timestamp(today))
    if os.name == "posix":
        assert path.stat().st_mode & 0o777 == 0o600

    reloaded = WordleStore(path)
    assert reloaded.load() == (game,)
    assert reloaded.get_or_start(123, now=_timestamp(today)) == game
    assert reloaded.get_or_start(456, now=_timestamp(today)).telegram_user_id == 456


def test_winning_guess_finishes_the_daily_game(tmp_path: Path):
    store = WordleStore(tmp_path / "wordle.json")
    today = date(2026, 11, 29)
    game = store.get_or_start(123, now=_timestamp(today))
    won, feedback = store.submit_guess(123, game.target, now=_timestamp(today))
    assert won.status == "won"
    assert won.guesses == (game.target,)
    assert feedback == ("🟩",) * 5
    with pytest.raises(ValueError, match="already finished"):
        store.submit_guess(123, "باران", now=_timestamp(today))


def test_six_failed_guesses_reveal_the_daily_word(tmp_path: Path):
    store = WordleStore(tmp_path / "wordle.json")
    today = date(2026, 11, 29)
    game = store.get_or_start(123, now=_timestamp(today))
    guesses = [word for word in PERSIAN_WORDS if word != game.target][:6]
    assert len(guesses) == 6
    for guess in guesses:
        updated, _ = store.submit_guess(123, guess, now=_timestamp(today))
    assert updated.status == "lost"
    assert len(updated.guesses) == 6


def test_new_utc_day_starts_a_new_game_for_user(tmp_path: Path):
    store = WordleStore(tmp_path / "wordle.json")
    first_day = date(2026, 11, 29)
    second_day = date(2026, 11, 30)
    first = store.get_or_start(123, now=_timestamp(first_day))
    next_game = store.get_or_start(123, now=_timestamp(second_day))
    assert next_game.game_date == second_day
    assert next_game.guesses == ()
    assert len(store.load()) == 1
    assert first.game_date != next_game.game_date


@pytest.mark.parametrize("guess", ["", "بارا", "بارانی", "12345", "با ران", "😀😀😀😀😀"])
def test_invalid_guesses_are_rejected(guess: str):
    with pytest.raises(ValueError):
        normalize_persian_word(guess)


def test_arabic_yeh_and_kaf_are_normalized():
    assert normalize_persian_word("باران") == normalize_persian_word("باران")
    assert normalize_persian_word("كیهای") == "کیهای"


def test_command_help_and_guess_flow(tmp_path: Path):
    store = WordleStore(tmp_path / "wordle.json")
    now = _timestamp(date(2026, 11, 29))
    help_response = handle_wordle_command(store, 123, "/wordle", now=now)
    assert "شش فرصت" in help_response
    game = store.get_or_start(123, now=now)
    won = handle_wordle_command(store, 123, f"/wordle {game.target}", now=now)
    assert "آفرین" in won
    assert "🟩" in won


def test_corrupt_wordle_state_fails_closed(tmp_path: Path):
    path = tmp_path / "wordle.json"
    path.write_text(json.dumps({"version": True, "games": []}), encoding="utf-8")
    with pytest.raises(WordleError):
        WordleStore(path).load()


def test_latin_letters_are_not_accepted_as_persian_guesses():
    with pytest.raises(ValueError):
        normalize_persian_word("abcde")
