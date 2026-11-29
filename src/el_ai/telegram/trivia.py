"""Daily Persian trivia questions with private per-user answer state."""

from __future__ import annotations

import hashlib
import json
import os
import stat
import tempfile
import time
from dataclasses import dataclass
from datetime import date, datetime, timezone
from pathlib import Path

MAX_PLAYERS = 4096
MAX_STATE_BYTES = 1024 * 1024
MAX_OWNER_ID = 9_223_372_036_854_775_807
OPTIONS = ("A", "B", "C", "D")
_OPTION_ALIASES = {
    "A": "A", "B": "B", "C": "C", "D": "D",
    "1": "A", "2": "B", "3": "C", "4": "D",
    "۱": "A", "۲": "B", "۳": "C", "۴": "D",
    "١": "A", "٢": "B", "٣": "C", "٤": "D",
}


@dataclass(frozen=True, slots=True)
class TriviaQuestion:
    question_id: str
    prompt: str
    options: tuple[str, str, str, str]
    correct_option: str
    explanation: str


TRIVIA_QUESTIONS = (
    TriviaQuestion(
        "largest-planet",
        "بزرگ‌ترین سیارهٔ منظومهٔ شمسی کدام است؟",
        ("زمین", "مشتری", "زحل", "مریخ"),
        "B",
        "مشتری بزرگ‌ترین سیارهٔ منظومهٔ شمسی است.",
    ),
    TriviaQuestion(
        "gold-symbol",
        "نماد شیمیایی طلا چیست؟",
        ("Ag", "Fe", "Au", "Cu"),
        "C",
        "نماد Au از نام لاتین طلا، Aurum، گرفته شده است.",
    ),
    TriviaQuestion(
        "hexagon-sides",
        "یک شش‌ضلعی چند ضلع دارد؟",
        ("پنج", "شش", "هفت", "هشت"),
        "B",
        "شش‌ضلعی، همان‌طور که از نامش پیداست، شش ضلع دارد.",
    ),
    TriviaQuestion(
        "largest-ocean",
        "بزرگ‌ترین اقیانوس زمین کدام است؟",
        ("اطلس", "هند", "منجمد شمالی", "آرام"),
        "D",
        "اقیانوس آرام بزرگ‌ترین اقیانوس زمین است.",
    ),
    TriviaQuestion(
        "temperature-tool",
        "کدام ابزار برای اندازه‌گیری دما به کار می‌رود؟",
        ("فشارسنج", "دماسنج", "سرعت‌سنج", "قطب‌نما"),
        "B",
        "دماسنج برای اندازه‌گیری دما استفاده می‌شود.",
    ),
    TriviaQuestion(
        "photosynthesis-gas",
        "گیاهان در فرایند فتوسنتز کدام گاز را جذب می‌کنند؟",
        ("اکسیژن", "نیتروژن", "دی‌اکسید کربن", "هیدروژن"),
        "C",
        "گیاهان در فتوسنتز دی‌اکسید کربن را جذب می‌کنند و اکسیژن آزاد می‌کنند.",
    ),
    TriviaQuestion(
        "japan-capital",
        "پایتخت ژاپن کدام شهر است؟",
        ("کیوتو", "توکیو", "اوساکا", "ناگویا"),
        "B",
        "توکیو پایتخت ژاپن است.",
    ),
    TriviaQuestion(
        "heart-function",
        "کدام اندام خون را در بدن به گردش درمی‌آورد؟",
        ("ریه", "کبد", "معده", "قلب"),
        "D",
        "قلب با انقباض‌های منظم خون را پمپ می‌کند.",
    ),
    TriviaQuestion(
        "solar-center",
        "مرکز منظومهٔ شمسی کدام جرم آسمانی است؟",
        ("ماه", "مشتری", "خورشید", "زمین"),
        "C",
        "خورشید در مرکز منظومهٔ شمسی قرار دارد.",
    ),
    TriviaQuestion(
        "binary-base",
        "مبنای دستگاه عددی دودویی چند است؟",
        ("دو", "هشت", "ده", "شانزده"),
        "A",
        "دستگاه دودویی فقط از دو رقم صفر و یک استفاده می‌کند.",
    ),
    TriviaQuestion(
        "saturn-rings",
        "کدام سیاره به حلقه‌های گسترده و شناخته‌شده‌اش مشهور است؟",
        ("عطارد", "زهره", "زحل", "مریخ"),
        "C",
        "حلقه‌های زحل از یخ و ذرات سنگی تشکیل شده‌اند.",
    ),
    TriviaQuestion(
        "triangle-degrees",
        "مجموع زاویه‌های داخلی یک مثلث در هندسهٔ اقلیدسی چند درجه است؟",
        ("۹۰", "۱۸۰", "۲۷۰", "۳۶۰"),
        "B",
        "مجموع سه زاویهٔ داخلی هر مثلث در هندسهٔ اقلیدسی ۱۸۰ درجه است.",
    ),
    TriviaQuestion(
        "water-formula",
        "فرمول شیمیایی آب چیست؟",
        ("CO₂", "O₂", "NaCl", "H₂O"),
        "D",
        "هر مولکول آب از دو اتم هیدروژن و یک اتم اکسیژن ساخته شده است.",
    ),
    TriviaQuestion(
        "sahara-continent",
        "بیابان بزرگ صحرا در کدام قاره قرار دارد؟",
        ("آسیا", "آفریقا", "استرالیا", "آمریکای جنوبی"),
        "B",
        "صحرای بزرگ آفریقا در شمال قارهٔ آفریقا گسترده شده است.",
    ),
    TriviaQuestion(
        "plant-water",
        "کدام بخش گیاه معمولاً آب را از خاک جذب می‌کند؟",
        ("ریشه", "گلبرگ", "میوه", "ساقهٔ گل"),
        "A",
        "ریشه‌ها آب و مواد معدنی را از خاک جذب می‌کنند.",
    ),
    TriviaQuestion(
        "nile-river",
        "رود نیل به‌طور عمده با کدام کشور پیوند دارد؟",
        ("نروژ", "کانادا", "مصر", "ژاپن"),
        "C",
        "رود نیل از شمال‌شرقی آفریقا می‌گذرد و نقش مهمی در تاریخ مصر داشته است.",
    ),
    TriviaQuestion(
        "earth-star",
        "نزدیک‌ترین ستاره به زمین کدام است؟",
        ("سیروس", "خورشید", "وگا", "قطبی"),
        "B",
        "خورشید نزدیک‌ترین ستاره به زمین است.",
    ),
    TriviaQuestion(
        "rainbow-colors",
        "در دسته‌بندی رایج، رنگین‌کمان چند رنگ دارد؟",
        ("پنج", "شش", "هفت", "هشت"),
        "C",
        "در دسته‌بندی آموزشی رایج، هفت رنگ برای رنگین‌کمان در نظر گرفته می‌شود.",
    ),
    TriviaQuestion(
        "computer-cpu",
        "کدام قطعه معمولاً به‌عنوان واحد پردازش مرکزی رایانه شناخته می‌شود؟",
        ("RAM", "CPU", "SSD", "GPU"),
        "B",
        "CPU مخفف واحد پردازش مرکزی است.",
    ),
    TriviaQuestion(
        "mars-color",
        "کدام سیاره به سیارهٔ سرخ معروف است؟",
        ("زهره", "مشتری", "نپتون", "مریخ"),
        "D",
        "وجود ترکیبات اکسید آهن در سطح مریخ به رنگ سرخ آن کمک می‌کند.",
    ),
)


class TriviaError(RuntimeError):
    """Raised when stored trivia state is invalid or cannot be safely persisted."""


@dataclass(frozen=True, slots=True)
class TriviaAttempt:
    telegram_user_id: int
    game_date: date
    question_id: str
    selected_option: str | None
    answered_at: int | None
    is_correct: bool | None


def question_for_day(game_date: date) -> TriviaQuestion:
    digest = hashlib.sha256(
        f"MR_SIAVASH_EL_AI_TRIVIA_V1:{game_date.isoformat()}".encode("ascii")
    ).digest()
    index = int.from_bytes(digest[:8], "big") % len(TRIVIA_QUESTIONS)
    return TRIVIA_QUESTIONS[index]


class TriviaStore:
    """Persist one daily trivia attempt per Telegram user."""

    def __init__(self, path: Path) -> None:
        self._path = Path(path)
        self._attempts: list[TriviaAttempt] | None = None

    def load(self) -> tuple[TriviaAttempt, ...]:
        flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
        try:
            descriptor = os.open(self._path, flags)
        except FileNotFoundError:
            self._attempts = []
            return ()
        except OSError as exc:
            raise TriviaError("Could not safely open trivia state") from exc

        try:
            metadata = os.fstat(descriptor)
            if not stat.S_ISREG(metadata.st_mode) or metadata.st_size > MAX_STATE_BYTES:
                raise TriviaError("Trivia state is not a bounded regular file")
            with os.fdopen(descriptor, "r", encoding="utf-8") as handle:
                descriptor = -1
                raw = handle.read(MAX_STATE_BYTES + 1)
            if len(raw.encode("utf-8")) > MAX_STATE_BYTES:
                raise TriviaError("Trivia state exceeds its size limit")
            payload = json.loads(raw)
        except TriviaError:
            raise
        except (OSError, UnicodeError, json.JSONDecodeError) as exc:
            raise TriviaError("Stored trivia state is invalid") from exc
        finally:
            if descriptor >= 0:
                os.close(descriptor)

        if (
            not isinstance(payload, dict)
            or set(payload) != {"version", "attempts"}
            or type(payload.get("version")) is not int
            or payload.get("version") != 1
            or not isinstance(payload.get("attempts"), list)
            or len(payload["attempts"]) > MAX_PLAYERS
        ):
            raise TriviaError("Stored trivia state has an unsupported schema")

        attempts: list[TriviaAttempt] = []
        seen_users: set[int] = set()
        required = {
            "telegram_user_id",
            "game_date",
            "question_id",
            "selected_option",
            "answered_at",
            "is_correct",
        }
        question_ids = {question.question_id for question in TRIVIA_QUESTIONS}
        for item in payload["attempts"]:
            if not isinstance(item, dict) or set(item) != required:
                raise TriviaError("Stored trivia attempt is invalid")
            user_id = item["telegram_user_id"]
            date_text = item["game_date"]
            question_id = item["question_id"]
            selected = item["selected_option"]
            answered_at = item["answered_at"]
            is_correct = item["is_correct"]
            if (
                isinstance(user_id, bool)
                or not isinstance(user_id, int)
                or not 1 <= user_id <= MAX_OWNER_ID
                or user_id in seen_users
                or not isinstance(date_text, str)
                or not isinstance(question_id, str)
                or question_id not in question_ids
                or (
                    selected is not None
                    and (not isinstance(selected, str) or selected not in OPTIONS)
                )
                or (
                    answered_at is not None
                    and (
                        isinstance(answered_at, bool)
                        or not isinstance(answered_at, int)
                        or not 1 <= answered_at <= 253_402_300_799
                    )
                )
                or (is_correct is not None and type(is_correct) is not bool)
                or (
                    (selected is None) != (answered_at is None)
                    or (selected is None) != (is_correct is None)
                )
            ):
                raise TriviaError("Stored trivia attempt fields failed validation")
            try:
                game_date = date.fromisoformat(date_text)
            except ValueError as exc:
                raise TriviaError("Stored trivia date is invalid") from exc
            if game_date.isoformat() != date_text:
                raise TriviaError("Stored trivia date is not canonical")
            if (
                answered_at is not None
                and datetime.fromtimestamp(answered_at, tz=timezone.utc).date() != game_date
            ):
                raise TriviaError("Stored trivia answer time does not match its game date")
            expected_question = question_for_day(game_date)
            if question_id != expected_question.question_id:
                raise TriviaError("Stored trivia question does not match the daily seed")
            if selected is not None:
                expected_result = selected == expected_question.correct_option
                if is_correct is not expected_result:
                    raise TriviaError("Stored trivia answer result is inconsistent")
            seen_users.add(user_id)
            attempts.append(
                TriviaAttempt(
                    telegram_user_id=user_id,
                    game_date=game_date,
                    question_id=question_id,
                    selected_option=selected,
                    answered_at=answered_at,
                    is_correct=is_correct,
                )
            )
        self._attempts = attempts
        return tuple(attempts)

    def get_or_start(
        self,
        telegram_user_id: int,
        *,
        now: int | None = None,
    ) -> TriviaAttempt:
        self._validate_user_id(telegram_user_id)
        timestamp = int(time.time()) if now is None else now
        self._validate_timestamp(timestamp)
        today = datetime.fromtimestamp(timestamp, tz=timezone.utc).date()
        attempts = self._ensure_loaded()
        for attempt in attempts:
            if attempt.telegram_user_id == telegram_user_id and attempt.game_date == today:
                return attempt
        if (
            not any(attempt.telegram_user_id == telegram_user_id for attempt in attempts)
            and len(attempts) >= MAX_PLAYERS
        ):
            raise TriviaError("The daily trivia player limit has been reached")
        new_attempt = TriviaAttempt(
            telegram_user_id=telegram_user_id,
            game_date=today,
            question_id=question_for_day(today).question_id,
            selected_option=None,
            answered_at=None,
            is_correct=None,
        )
        retained = [
            attempt for attempt in attempts
            if attempt.telegram_user_id != telegram_user_id
        ]
        self._replace(retained + [new_attempt])
        return new_attempt

    def answer(
        self,
        telegram_user_id: int,
        option: str,
        *,
        now: int | None = None,
    ) -> tuple[TriviaAttempt, bool]:
        self._validate_user_id(telegram_user_id)
        normalized_option = normalize_option(option)
        timestamp = int(time.time()) if now is None else now
        self._validate_timestamp(timestamp)
        attempt = self.get_or_start(telegram_user_id, now=timestamp)
        if attempt.selected_option is not None:
            raise ValueError("Today's trivia question has already been answered")
        question = question_for_day(attempt.game_date)
        updated = TriviaAttempt(
            telegram_user_id=telegram_user_id,
            game_date=attempt.game_date,
            question_id=attempt.question_id,
            selected_option=normalized_option,
            answered_at=timestamp,
            is_correct=normalized_option == question.correct_option,
        )
        self._replace([
            updated if item.telegram_user_id == telegram_user_id else item
            for item in self._ensure_loaded()
        ])
        return updated, bool(updated.is_correct)

    def list_for_user(self, telegram_user_id: int) -> tuple[TriviaAttempt, ...]:
        self._validate_user_id(telegram_user_id)
        return tuple(
            item for item in self._ensure_loaded()
            if item.telegram_user_id == telegram_user_id
        )

    def _ensure_loaded(self) -> list[TriviaAttempt]:
        if self._attempts is None:
            self.load()
        return self._attempts if self._attempts is not None else []

    def _replace(self, attempts: list[TriviaAttempt]) -> None:
        previous = self._attempts
        self._attempts = attempts
        try:
            self._save()
        except TriviaError:
            self._attempts = previous
            raise

    def _save(self) -> None:
        temporary_path: str | None = None
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            payload = {
                "version": 1,
                "attempts": [
                    {
                        "telegram_user_id": item.telegram_user_id,
                        "game_date": item.game_date.isoformat(),
                        "question_id": item.question_id,
                        "selected_option": item.selected_option,
                        "answered_at": item.answered_at,
                        "is_correct": item.is_correct,
                    }
                    for item in self._ensure_loaded()
                ],
            }
            raw = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\n"
            if len(raw.encode("utf-8")) > MAX_STATE_BYTES:
                raise TriviaError("Trivia state exceeds its size limit")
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
        except TriviaError:
            raise
        except (OSError, UnicodeError) as exc:
            raise TriviaError("Could not persist trivia state") from exc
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
            raise ValueError("Trivia timestamp is outside the supported range")


def normalize_option(value: str) -> str:
    if not isinstance(value, str):
        raise ValueError("Trivia answer must be text")
    normalized = value.strip().upper()
    if normalized not in _OPTION_ALIASES:
        raise ValueError("Choose A, B, C, D or 1, 2, 3, 4")
    return _OPTION_ALIASES[normalized]


def render_question(question: TriviaQuestion, attempt: TriviaAttempt) -> str:
    rows = [
        f"{label}) {answer}"
        for label, answer in zip(OPTIONS, question.options, strict=True)
    ]
    result = "\n".join(rows)
    if attempt.selected_option is None:
        footer = "برای ثبت پاسخ بفرست: /trivia A  (یا B، C، D)"
    elif attempt.is_correct:
        footer = f"پاسخ درست بود! ✅\n{question.explanation}"
    else:
        footer = (
            f"این پاسخ درست نبود. پاسخ صحیح: {question.correct_option}) "
            f"{question.options[OPTIONS.index(question.correct_option)]}\n"
            f"{question.explanation}"
        )
    return (
        f"Trivia روزانه · {attempt.game_date.isoformat()}\n"
        f"{question.prompt}\n\n{result}\n\n{footer}"
    )


def handle_trivia_command(
    store: TriviaStore,
    telegram_user_id: int,
    text: str,
    *,
    now: int | None = None,
) -> str:
    """Show today's question or record a single answer for the private user."""
    if not isinstance(text, str):
        return "متن فرمان Trivia معتبر نیست."
    parts = text.strip().split(maxsplit=1)
    if not parts or parts[0].split("@", 1)[0].lower() != "/trivia":
        return "فرمان Trivia معتبر نیست."
    argument = parts[1].strip() if len(parts) > 1 else ""
    try:
        if not argument or argument.lower() in {"help", "راهنما"}:
            attempt = store.get_or_start(telegram_user_id, now=now)
        else:
            attempt, _correct = store.answer(
                telegram_user_id,
                argument,
                now=now,
            )
        question = question_for_day(attempt.game_date)
        return render_question(question, attempt)
    except ValueError as exc:
        if "already been answered" in str(exc):
            try:
                attempt = store.get_or_start(telegram_user_id, now=now)
                return render_question(question_for_day(attempt.game_date), attempt)
            except (ValueError, TriviaError):
                return "پرسش امروز در دسترس نیست."
        return "پاسخ نامعتبر است؛ یکی از گزینه‌های A، B، C، D یا ۱ تا ۴ را بفرست."
    except TriviaError:
        return "پرسش امروز ذخیره نشد؛ وضعیت تغییری نکرد."
