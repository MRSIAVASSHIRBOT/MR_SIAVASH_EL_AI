"""Daily Persian Wordle with bounded per-user private game state."""

from __future__ import annotations

import hashlib
import json
import os
import stat
import tempfile
import time
import unicodedata
from collections import Counter
from dataclasses import dataclass
from datetime import date, datetime, timezone
from pathlib import Path

MAX_PLAYERS = 4096
MAX_STATE_BYTES = 2 * 1024 * 1024
MAX_GUESSES = 6
WORD_LENGTH = 5
_WORD_NORMALIZATION = str.maketrans({"ك": "ک", "ي": "ی", "ى": "ی"})
PERSIAN_WORDS = (
    "باران",
    "بهاری",
    "پرواز",
    "ستاره",
    "پاییز",
    "گلدان",
    "باغچه",
    "سپیده",
    "شکوفه",
    "لبخند",
    "پرنده",
    "روستا",
    "دنیای",
    "آذرخش",
    "بنفشه",
    "خواهر",
    "برادر",
    "شیرین",
    "کیهان",
    "آرامش",
    "طوفان",
    "خوراک",
    "آسمان",
    "زمانه",
    "کبوتر",
    "کارگر",
    "فرشته",
    "پندار",
    "تماشا",
    "مدرسه",
    "دوستی",
    "شجاعت",
    "مرداد",
    "جوانی",
    "علاقه",
    "خاطره",
    "مبارک",
    "آویشن",
    "مدینه",
    "انگور",
    "گلزار",
    "دریچه",
)
WORD_SET = frozenset(PERSIAN_WORDS)
MAX_OWNER_ID = 9_223_372_036_854_775_807


class WordleError(RuntimeError):
    """Raised when Wordle state is invalid or cannot be safely persisted."""


@dataclass(frozen=True, slots=True)
class WordleGame:
    telegram_user_id: int
    game_date: date
    target: str
    guesses: tuple[str, ...]
    status: str


def normalize_persian_word(value: str) -> str:
    if not isinstance(value, str):
        raise ValueError("Word must be text")
    normalized = unicodedata.normalize("NFC", value.strip()).translate(
        _WORD_NORMALIZATION
    )
    if (
        len(normalized) != WORD_LENGTH
        or any(
            not ("\u0600" <= character <= "\u06FF")
            or not unicodedata.category(character).startswith("L")
            for character in normalized
        )
    ):
        raise ValueError("Guess must contain exactly five Persian letters")
    return normalized


def daily_word(game_date: date) -> str:
    """Choose one deterministic common answer for each UTC calendar date."""
    digest = hashlib.sha256(
        f"MR_SIAVASH_EL_AI_WORDLE_V1:{game_date.isoformat()}".encode("ascii")
    ).digest()
    index = int.from_bytes(digest[:8], "big") % len(PERSIAN_WORDS)
    return PERSIAN_WORDS[index]


def score_guess(target: str, guess: str) -> tuple[str, ...]:
    """Score duplicate letters using Wordle's exact two-pass accounting."""
    normalized_target = normalize_persian_word(target)
    normalized_guess = normalize_persian_word(guess)
    result = ["⬛"] * WORD_LENGTH
    remaining = Counter(normalized_target)

    for index, (target_letter, guessed_letter) in enumerate(
        zip(normalized_target, normalized_guess, strict=True)
    ):
        if guessed_letter == target_letter:
            result[index] = "🟩"
            remaining[guessed_letter] -= 1

    for index, guessed_letter in enumerate(normalized_guess):
        if result[index] == "🟩":
            continue
        if remaining[guessed_letter] > 0:
            result[index] = "🟨"
            remaining[guessed_letter] -= 1
    return tuple(result)


class WordleStore:
    """Persist one private daily game per Telegram user."""

    def __init__(self, path: Path) -> None:
        self._path = Path(path)
        self._games: list[WordleGame] | None = None

    def load(self) -> tuple[WordleGame, ...]:
        flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
        try:
            descriptor = os.open(self._path, flags)
        except FileNotFoundError:
            self._games = []
            return ()
        except OSError as exc:
            raise WordleError("Could not safely open Wordle state") from exc

        try:
            metadata = os.fstat(descriptor)
            if (
                not stat.S_ISREG(metadata.st_mode)
                or metadata.st_size > MAX_STATE_BYTES
            ):
                raise WordleError("Wordle state is not a bounded regular file")
            with os.fdopen(descriptor, "r", encoding="utf-8") as handle:
                descriptor = -1
                raw = handle.read(MAX_STATE_BYTES + 1)
            if len(raw.encode("utf-8")) > MAX_STATE_BYTES:
                raise WordleError("Wordle state exceeds its size limit")
            payload = json.loads(raw)
        except WordleError:
            raise
        except (OSError, UnicodeError, json.JSONDecodeError) as exc:
            raise WordleError("Stored Wordle state is invalid") from exc
        finally:
            if descriptor >= 0:
                os.close(descriptor)

        if (
            not isinstance(payload, dict)
            or set(payload) != {"version", "games"}
            or type(payload.get("version")) is not int
            or payload.get("version") != 1
            or not isinstance(payload.get("games"), list)
            or len(payload["games"]) > MAX_PLAYERS
        ):
            raise WordleError("Stored Wordle state has an unsupported schema")

        games: list[WordleGame] = []
        seen_users: set[int] = set()
        required = {
            "telegram_user_id",
            "game_date",
            "target",
            "guesses",
            "status",
        }
        for item in payload["games"]:
            if not isinstance(item, dict) or set(item) != required:
                raise WordleError("Stored Wordle game is invalid")
            user_id = item["telegram_user_id"]
            game_date_text = item["game_date"]
            target = item["target"]
            raw_guesses = item["guesses"]
            status = item["status"]
            if (
                isinstance(user_id, bool)
                or not isinstance(user_id, int)
                or not 1 <= user_id <= MAX_OWNER_ID
                or user_id in seen_users
                or not isinstance(game_date_text, str)
                or not isinstance(raw_guesses, list)
                or len(raw_guesses) > MAX_GUESSES
                or not isinstance(status, str)
                or status not in {"playing", "won", "lost"}
            ):
                raise WordleError("Stored Wordle game fields failed validation")
            try:
                game_date = date.fromisoformat(game_date_text)
                canonical_target = normalize_persian_word(target)
                guesses = tuple(normalize_persian_word(word) for word in raw_guesses)
            except (ValueError, TypeError) as exc:
                raise WordleError("Stored Wordle game content failed validation") from exc
            if (
                game_date.isoformat() != game_date_text
                or canonical_target not in WORD_SET
                or canonical_target != target
                or any(word != raw for word, raw in zip(guesses, raw_guesses, strict=True))
                or len(set(guesses)) != len(guesses)
            ):
                raise WordleError("Stored Wordle game content is not canonical")
            if (
                status == "playing" and (
                    len(guesses) >= MAX_GUESSES or canonical_target in guesses
                )
            ) or (
                status == "won" and (
                    not guesses
                    or guesses[-1] != canonical_target
                    or canonical_target in guesses[:-1]
                )
            ) or (
                status == "lost" and (
                    len(guesses) != MAX_GUESSES or canonical_target in guesses
                )
            ):
                raise WordleError("Stored Wordle game status is inconsistent")
            seen_users.add(user_id)
            games.append(
                WordleGame(
                    telegram_user_id=user_id,
                    game_date=game_date,
                    target=canonical_target,
                    guesses=guesses,
                    status=status,
                )
            )
        self._games = games
        return tuple(games)

    def list_for_user(self, telegram_user_id: int) -> tuple[WordleGame, ...]:
        """Return only the requesting user's retained daily game state."""
        self._validate_user_id(telegram_user_id)
        return tuple(
            game for game in self._ensure_loaded()
            if game.telegram_user_id == telegram_user_id
        )

    def get_or_start(
        self,
        telegram_user_id: int,
        *,
        now: int | None = None,
    ) -> WordleGame:
        self._validate_user_id(telegram_user_id)
        timestamp = int(time.time()) if now is None else now
        self._validate_timestamp(timestamp)
        today = datetime.fromtimestamp(timestamp, tz=timezone.utc).date()
        games = self._ensure_loaded()
        for game in games:
            if game.telegram_user_id == telegram_user_id and game.game_date == today:
                return game
        known_player = any(
            game.telegram_user_id == telegram_user_id for game in games
        )
        if not known_player and len(games) >= MAX_PLAYERS:
            raise WordleError("The daily Wordle player limit has been reached")
        game = WordleGame(
            telegram_user_id=telegram_user_id,
            game_date=today,
            target=daily_word(today),
            guesses=(),
            status="playing",
        )
        retained = [
            item for item in games
            if item.telegram_user_id != telegram_user_id
        ]
        self._replace(retained + [game])
        return game

    def submit_guess(
        self,
        telegram_user_id: int,
        guess: str,
        *,
        now: int | None = None,
    ) -> tuple[WordleGame, tuple[str, ...]]:
        normalized_guess = normalize_persian_word(guess)
        timestamp = int(time.time()) if now is None else now
        game = self.get_or_start(telegram_user_id, now=timestamp)
        if game.status != "playing":
            raise ValueError("Today's Wordle game is already finished")
        if normalized_guess in game.guesses:
            raise ValueError("This guess has already been submitted")
        guesses = game.guesses + (normalized_guess,)
        if normalized_guess == game.target:
            status = "won"
        elif len(guesses) >= MAX_GUESSES:
            status = "lost"
        else:
            status = "playing"
        updated_game = WordleGame(
            telegram_user_id=game.telegram_user_id,
            game_date=game.game_date,
            target=game.target,
            guesses=guesses,
            status=status,
        )
        games = self._ensure_loaded()
        self._replace([
            updated_game if item.telegram_user_id == telegram_user_id else item
            for item in games
        ])
        return updated_game, score_guess(game.target, normalized_guess)

    def _ensure_loaded(self) -> list[WordleGame]:
        if self._games is None:
            self.load()
        return self._games if self._games is not None else []

    def _replace(self, games: list[WordleGame]) -> None:
        previous = self._games
        self._games = games
        try:
            self._save()
        except WordleError:
            self._games = previous
            raise

    def _save(self) -> None:
        temporary_path: str | None = None
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            payload = {
                "version": 1,
                "games": [
                    {
                        "telegram_user_id": game.telegram_user_id,
                        "game_date": game.game_date.isoformat(),
                        "target": game.target,
                        "guesses": list(game.guesses),
                        "status": game.status,
                    }
                    for game in self._ensure_loaded()
                ],
            }
            raw = json.dumps(
                payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")
            ) + "\n"
            if len(raw.encode("utf-8")) > MAX_STATE_BYTES:
                raise WordleError("Wordle state exceeds its size limit")
            descriptor, temporary_path = tempfile.mkstemp(
                prefix=f".{self._path.name}.",
                suffix=".tmp",
                dir=self._path.parent,
            )
            if hasattr(os, "fchmod"):
                os.fchmod(descriptor, 0o600)
            else:
                os.chmod(temporary_path, 0o600)
            with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
                handle.write(raw)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temporary_path, self._path)
            temporary_path = None
            if hasattr(os, "O_DIRECTORY"):
                directory_fd = os.open(self._path.parent, os.O_RDONLY | os.O_DIRECTORY)
                try:
                    os.fsync(directory_fd)
                finally:
                    os.close(directory_fd)
        except WordleError:
            raise
        except (OSError, UnicodeError) as exc:
            raise WordleError("Could not persist Wordle state") from exc
        finally:
            if temporary_path is not None:
                try:
                    os.unlink(temporary_path)
                except FileNotFoundError:
                    pass

    @staticmethod
    def _validate_user_id(value: int) -> None:
        if (
            isinstance(value, bool)
            or not isinstance(value, int)
            or not 1 <= value <= MAX_OWNER_ID
        ):
            raise ValueError("Telegram user ID is outside the supported range")

    @staticmethod
    def _validate_timestamp(value: int) -> None:
        if (
            isinstance(value, bool)
            or not isinstance(value, int)
            or not 1 <= value <= 253_402_300_799
        ):
            raise ValueError("Wordle timestamp is outside the supported range")


def render_wordle(game: WordleGame) -> str:
    rows = []
    for guess in game.guesses:
        marks = score_guess(game.target, guess)
        rows.append(" ".join(
            f"{letter}{mark}" for letter, mark in zip(guess, marks, strict=True)
        ))
    board = "\n".join(rows) if rows else "هنوز حدسی ثبت نشده است."
    if game.status == "won":
        ending = f"آفرین! کلمه را در {len(game.guesses)} حدس پیدا کردی. 🎉"
    elif game.status == "lost":
        ending = f"فرصت امروز تمام شد. کلمهٔ امروز: {game.target}"
    else:
        ending = f"حدس باقی‌مانده: {MAX_GUESSES - len(game.guesses)}"
    return (
        f"Wordle فارسی · {game.game_date.isoformat()}\n"
        "یک واژهٔ پنج‌حرفی را حدس بزن.\n"
        "🟩 جای درست · 🟨 در واژه هست، جای دیگر · ⬛ در واژه نیست\n\n"
        f"{board}\n\n{ending}"
    )


def handle_wordle_command(
    store: WordleStore,
    telegram_user_id: int,
    text: str,
    *,
    now: int | None = None,
) -> str:
    """Start/view or submit a guess to the user's daily private Wordle game."""
    if not isinstance(text, str):
        return "متن فرمان Wordle معتبر نیست."
    parts = text.strip().split(maxsplit=1)
    if not parts or parts[0].split("@", 1)[0].lower() != "/wordle":
        return "فرمان Wordle معتبر نیست."
    argument = parts[1].strip() if len(parts) > 1 else ""
    try:
        if not argument or argument.lower() in {"help", "راهنما"}:
            game = store.get_or_start(telegram_user_id, now=now)
            return (
                "راهنمای Wordle فارسی\n"
                "هر روز یک کلمهٔ پنج‌حرفی مشترک وجود دارد و شش فرصت داری.\n"
                "برای فرستادن حدس: /wordle کلمه\n\n"
                + render_wordle(game)
            )
        game, _feedback = store.submit_guess(
            telegram_user_id,
            argument,
            now=now,
        )
        return render_wordle(game)
    except ValueError as exc:
        if "already finished" in str(exc):
            try:
                return render_wordle(store.get_or_start(telegram_user_id, now=now))
            except (ValueError, WordleError):
                return "بازی امروز در دسترس نیست."
        if "already been submitted" in str(exc):
            return "این واژه را امروز قبلاً حدس زده‌ای."
        return "حدس باید دقیقاً پنج حرف فارسی باشد؛ فاصله و عدد پذیرفته نیست."
    except WordleError:
        return "بازی امروز ذخیره نشد؛ وضعیت تغییری نکرد."
