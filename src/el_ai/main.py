"""Long-polling runtime for local development and controlled first release."""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import math
import os
import re
import signal
import time
from pathlib import Path
from uuid import NAMESPACE_URL, UUID, uuid5

from dotenv import load_dotenv

from el_ai.config import ConfigurationError, Settings
from el_ai.capabilities import CAPABILITY_DOMAINS, format_capability_catalogue
from el_ai.integrations.hub import HubClient, HubClientError, HubNotPairedError
from el_ai.iran.validation import is_valid_iranian_national_id
from el_ai.integrations.identity import InstanceIdentityError, load_or_create_client_id
from el_ai.integrations.conversation_keys import KeyringConversationKeyProvider
from el_ai.integrations.pollinations_images import PollinationsImageClient
from el_ai.integrations.secrets import KeyringCredentialStore, build_credential_store
from el_ai.integrations.local_agent import (
    LocalAgentClient,
    LocalAgentError,
    handle_owner_local_agent_command,
)
from el_ai.integrations.site_gateway import SiteGatewayClient, SiteGatewayError
from el_ai.observability import RuntimeMetrics
from el_ai.telegram.access import AccessController
from el_ai.telegram.analytics import AnalyticsError, AnalyticsStore, category_for_command
from el_ai.telegram.business_connections import (
    BusinessConnectionError,
    BusinessConnectionStore,
)
from el_ai.telegram.business_processor import BusinessEventProcessor, BusinessEventResult
from el_ai.telegram.api import TelegramAPIError, TelegramBotAPI, split_telegram_message
from el_ai.telegram.bookmarks import BookmarkError, BookmarkStore, handle_bookmark_command
from el_ai.telegram.habits import HabitError, HabitStore, handle_habit_command
from el_ai.telegram.inline import build_inline_results
from el_ai.telegram.wordle import WordleError, WordleStore, handle_wordle_command
from el_ai.telegram.trivia import TriviaError, TriviaStore, handle_trivia_command
from el_ai.telegram.gamification import GamificationError, GamificationStore, handle_gamification_command
from el_ai.telegram.bridge import BridgeJob, TelegramBridgeClient, TelegramBridgeError
from el_ai.telegram.bridge_worker import TelegramBridgeWorker
from el_ai.telegram.cursor import UpdateCursor, UpdateCursorError
from el_ai.telegram.delivery import (
    DeliveryStore,
    DeliveryStoreError,
    send_update_document,
    send_update_response,
)
from el_ai.telegram.file_processing import process_attachment_bytes, process_telegram_attachment
from el_ai.telegram.file_shelf import (
    FileShelfError,
    FileShelfStore,
    MAX_FILE_BYTES,
    format_file_shelf_entries,
    parse_shelf_command,
    parse_shelf_save_caption,
)
from el_ai.telegram.media import generate_and_send_image
from el_ai.telegram.polls import parse_poll_command, send_update_poll
from el_ai.telegram.personal_profile import PersonalProfileError, PersonalProfileStore, handle_preferences_command
from el_ai.telegram.context import ContextPreviewError, render_context_preview
from el_ai.telegram.personal_export import PersonalExportError, build_personal_export
from el_ai.telegram.conversations import ConversationError, ConversationStore, handle_session_command
from el_ai.telegram.intent import IntentPreviewError, render_intent_review
from el_ai.telegram.pomodoro import PomodoroError, PomodoroStore, handle_pomodoro_command
from el_ai.telegram.reminders import ReminderError, ReminderStore, handle_reminder_command
from el_ai.telegram.router import MessageRouter
from el_ai.telegram.task_plan import TaskPlanError, TaskPlanStore
from el_ai.telegram.task_plan_orchestrator import (
    advance_ready_plan_steps,
    ensure_task_plan_binding,
)
from el_ai.telegram.task_plan_evaluation import evaluate_task_plan_evidence
from el_ai.telegram.task_watch import (
    TERMINAL_TASK_STATUSES,
    TaskWatch,
    TaskWatchError,
    TaskWatchStore,
)
from el_ai.telegram.updates import ParsedTelegramUpdate, TelegramUpdateError, parse_telegram_update
from el_ai.telegram.openmontage_import import (
    OpenMontageImportError,
    format_openmontage_import_response,
    has_openmontage_import_command,
    import_openmontage_bytes,
    import_openmontage_document,
    parse_openmontage_import_caption,
)

LOGGER = logging.getLogger("el_ai")

TASK_STATUSES = frozenset({
    "queued", "running", "waiting_approval", "succeeded",
    "failed", "cancelled", "rejected",
})
OWNER_HUB_COMMANDS = frozenset({
    "/pairinfo", "/pair", "/doctor", "/hub", "/tools", "/models", "/devices", "/deviceopen", "/devicestatus", "/agents", "/agent", "/capabilities", "/tasks", "/todo", "/memory", "/context", "/note", "/notes", "/memoryentry", "/memoryapprove", "/memorydream", "/memorycheck", "/task", "/taskstatus", "/taskprogress", "/taskplan", "/intent", "/agentplan", "/taskplanrun", "/taskplans", "/taskplanstatus", "/taskplanwatch", "/taskplancancel", "/taskplanpause", "/taskplanresume", "/taskplanspauseall", "/taskplansresumeall", "/taskplanevaluate", "/taskplanaccept", "/taskplanreject",
    "/taskresult", "/taskcancel", "/taskhistory", "/taskwatch", "/taskunwatch",
    "/taskwatches", "/videoproviders", "/videoroute",
    "/videohistory", "/videostatus", "/videocancel",
    "/videodrafts", "/videorenders", "/videorendercheck", "/videorender", "/videorenderstatus",
    "/videorenderdownload", "/videorendercancel",
    "/videoscenes", "/videoscenestatus", "/videoscenecancel",
    "/videoscenehistory", "/videosceneexport", "/openmontage", "/openmontageimport",
})

# This is intentionally narrower than OWNER_HUB_COMMANDS and must match the edge Worker.
BRIDGE_OWNER_COMMANDS = frozenset({
    "/pairinfo", "/doctor", "/hub", "/tools", "/devices", "/deviceopen", "/devicestatus", "/agents", "/agent", "/tasks", "/memory", "/note", "/notes", "/memoryentry", "/memoryapprove",
    "/memorydream", "/memorycheck", "/task", "/taskstatus", "/taskprogress",
    "/taskplan", "/agentplan", "/taskplanrun", "/taskplans", "/taskplanstatus",
    "/taskplancancel", "/taskplanpause", "/taskplanresume", "/taskplanspauseall", "/taskplansresumeall", "/taskplanevaluate", "/taskresult",
    "/taskcancel", "/taskhistory", "/videoproviders", "/videoroute",
    "/videohistory", "/videostatus", "/videocancel", "/videodrafts",
    "/videorenders", "/videorendercheck", "/videorender",
    "/videorenderstatus", "/videorendercancel", "/videoscenes",
    "/videoscenestatus", "/videoscenecancel", "/videoscenehistory",
    "/videosceneexport", "/openmontage", "/openmontageimport",
})

BRIDGE_AGENT_COMMANDS = frozenset({"/winstatus", "/wintasks", "/winprocesses"})


def _next_update_offset(offset: int | None, update_id: object) -> int | None:
    """Return the next Telegram offset after an update has been fully handled."""
    if isinstance(update_id, int) and not isinstance(update_id, bool):
        return max(offset or 0, update_id + 1)
    return offset


def _advance_update_cursor(
    cursor: UpdateCursor,
    offset: int | None,
    update_id: object,
) -> int | None:
    """Persist an acknowledged update before using its offset on the next poll."""
    next_offset = _next_update_offset(offset, update_id)
    if next_offset is not None and next_offset != offset:
        cursor.save(next_offset)
    return next_offset


def _telegram_retry_delay(error: TelegramAPIError, fallback_backoff: int) -> int:
    """Prefer Telegram's explicit flood-control delay over generic backoff."""
    return error.retry_after_seconds or fallback_backoff


def _process_business_update(
    update: ParsedTelegramUpdate,
    processor: BusinessEventProcessor,
) -> BusinessEventResult | None:
    """Dispatch only the separately normalized Business event, never a regular message."""
    if update.business_event is None:
        return None
    return processor.process(update)


def _format_result(value: dict[str, object]) -> str:
    """Serialize owner-scoped Hub results without dropping response content."""
    return json.dumps(value, ensure_ascii=False, indent=2, default=str)


def _parse_task_plan_spec(raw_steps: str) -> tuple[list[str], list[list[int]] | None]:
    """Parse sequential shorthand or an explicit 1-based dependency DAG.

    Explicit syntax: 1: Collect ; 2: Validate <- 1 ; 3: Publish <- 1,2.
    Dependencies must refer to earlier numbered steps; the store validates again.
    """
    parts = [part.strip() for part in raw_steps.split(";")]
    if any(not part for part in parts):
        raise ValueError("Task-plan steps cannot be empty")
    explicit = any("<-" in part or re.match(r"^\d+\s*:", part) for part in parts)
    if not explicit:
        return parts, None

    descriptions: list[str] = []
    dependencies: list[list[int]] = []
    for index, part in enumerate(parts):
        match = re.fullmatch(
            r"(\d+)\s*:\s*(.+?)(?:\s*<-\s*([\d,\s]+))?",
            part,
        )
        if match is None or int(match.group(1)) != index + 1:
            raise ValueError("Explicit task-plan steps must be numbered in order")
        description = match.group(2).strip()
        if not description:
            raise ValueError("Task-plan step description is empty")
        raw_dependencies = match.group(3)
        dependency_indexes: list[int] = []
        if raw_dependencies:
            for raw_dependency in raw_dependencies.split(","):
                number = int(raw_dependency.strip())
                if number < 1 or number > index:
                    raise ValueError("Dependencies must refer to earlier numbered steps")
                dependency_indexes.append(number - 1)
        if len(set(dependency_indexes)) != len(dependency_indexes):
            raise ValueError("A dependency cannot be repeated")
        descriptions.append(description)
        dependencies.append(dependency_indexes)
    return descriptions, dependencies


def _runtime_health_response(metrics: RuntimeMetrics) -> str:
    """Render aggregate polling health without exposing message or identity data."""
    return _format_result(metrics.snapshot())


async def _send_response(api: TelegramBotAPI, chat_id: int, response: str) -> None:
    """Deliver the complete response in chunks accepted by the Telegram Bot API."""
    for chunk in split_telegram_message(response):
        await api.send_message(chat_id, chunk)

def _owner_session_command(
    store: ConversationStore,
    access: AccessController,
    telegram_user_id: int,
    text: str,
) -> str:
    """Run the local session command only for the configured owner."""
    if not access.is_owner(telegram_user_id):
        return "مدیریت نشست‌ها فقط برای مالک ربات فعال است."
    try:
        return handle_session_command(store, telegram_user_id, text)
    except ConversationError as exc:
        if "Protected conversation-key storage is unavailable" in str(exc):
            return "Keyring امن برای دسترسی به تاریخچه در دسترس نیست؛ نشست‌ها بدون رمزگشایی یا ذخیرهٔ متن ساده غیرفعال می‌مانند."
        return "عملیات نشست انجام نشد؛ وضعیت ذخیره‌شده معتبر نیست یا مهاجرت لازم است."
    except ValueError:
        return "عملیات نشست انجام نشد؛ ورودی را بررسی کن و دوباره تلاش کن."


def _record_site_exchange(
    store: ConversationStore,
    access: AccessController,
    *,
    telegram_user_id: int,
    update_id: int,
    user_text: str,
    assistant_text: str,
) -> None:
    """Store a successful owner /site exchange only after local opt-in."""
    if not access.is_owner(telegram_user_id):
        return
    try:
        store.append_exchange(
            telegram_user_id,
            update_id,
            user_text,
            assistant_text,
        )
    except (ConversationError, ValueError):
        LOGGER.warning("Owner conversation history could not be updated")


def _build_hub_client(settings: Settings, client_id: str) -> HubClient | None:
    """Initialize Hub access only after the explicit integration opt-in."""
    if not settings.hub_integration_enabled or not settings.hub_api_base_url:
        return None
    store_mode = os.getenv("EL_AI_CREDENTIAL_STORE", "keyring").strip().lower()
    store = (
        KeyringCredentialStore()
        if store_mode == "keyring"
        else build_credential_store(settings.state_dir)
    )
    return HubClient(
        settings.hub_api_base_url,
        client_id,
        store,
        allow_remote=settings.hub_allow_remote,
        allow_render_private_network=settings.hub_allow_render_private_network,
    )


def _task_status_label(status: str) -> str:
    return {
        "queued": "در صف",
        "running": "در حال اجرا",
        "waiting_approval": "در انتظار تأیید",
        "succeeded": "موفق",
        "failed": "ناموفق",
        "cancelled": "لغوشده",
        "rejected": "ردشده",
    }.get(status, "نامشخص")


_TASK_EVENT_LABELS = {
    "task.submitted": "وظیفه ثبت شد",
    "task.approved": "وظیفه تأیید شد",
    "task.rejected": "وظیفه رد شد",
    "task.cancelled": "وظیفه لغو شد",
    "task.succeeded": "وظیفه تکمیل شد",
    "task.failed": "اجرای وظیفه ناموفق بود",
    "worker.task_started": "اجرای وظیفه آغاز شد",
    "worker.task_succeeded": "اجرای وظیفه تکمیل شد",
    "worker.task_failed": "اجرای وظیفه ناموفق بود",
    "worker.task_retry_scheduled": "تلاش مجدد زمان‌بندی شد",
    "worker.task_recovered": "وظیفه پس از وقفه بازیابی شد",
}


def _safe_progress_value(value: object, *, limit: int = 80) -> str:
    """Keep untrusted task/event labels printable and bounded for Telegram."""
    if not isinstance(value, str):
        return ""
    return "".join(
        character for character in value
        if character.isalnum() or character in "._-"
    )[:limit]


def _safe_progress_timestamp(value: object) -> str:
    if not isinstance(value, str):
        return ""
    return "".join(
        character for character in value
        if character.isdigit() or character in "TtZz:+-._"
    )[:40]


def _format_task_progress(
    task: dict[str, object],
    history: dict[str, object] | None,
    task_id: str,
) -> str:
    """Render a compact, owner-scoped task timeline without audit metadata."""
    status = task.get("status")
    if not isinstance(status, str) or status not in TASK_STATUSES:
        status = "unknown"
    lines = [
        "گزارش پیشرفت وظیفه",
        f"شناسه: {task_id}",
        f"وضعیت: {_task_status_label(status)}",
    ]
    task_type = _safe_progress_value(task.get("task_type"))
    if task_type:
        lines.append(f"نوع: {task_type}")
    created_at = _safe_progress_timestamp(task.get("created_at"))
    updated_at = _safe_progress_timestamp(task.get("updated_at"))
    if created_at:
        lines.append(f"ثبت: {created_at}")
    if updated_at:
        lines.append(f"آخرین به‌روزرسانی: {updated_at}")

    events = history.get("events") if isinstance(history, dict) else None
    visible_events = [event for event in events if isinstance(event, dict)][:5] if isinstance(events, list) else []
    if visible_events:
        lines.append("رویدادهای اخیر:")
        for event in visible_events:
            event_type = _safe_progress_value(event.get("event_type"))
            label = _TASK_EVENT_LABELS.get(
                event_type,
                event_type.replace(".", " ").replace("_", " ") or "رویداد",
            )
            outcome = event.get("outcome")
            outcome_label = (
                _task_status_label(outcome)
                if isinstance(outcome, str) and outcome in TASK_STATUSES
                else _safe_progress_value(outcome, limit=32)
            )
            timestamp = _safe_progress_timestamp(event.get("created_at"))
            detail = " · ".join(part for part in (timestamp, label, outcome_label) if part)
            lines.append(f"• {detail}")
    else:
        lines.append("هنوز رویداد قابل‌نمایشی برای این وظیفه ثبت نشده است.")

    next_cursor = history.get("next_cursor") if isinstance(history, dict) else None
    if (
        isinstance(next_cursor, str)
        and 1 <= len(next_cursor) <= 512
        and next_cursor.isascii()
        and all(character.isalnum() or character in "-_" for character in next_cursor)
        and history.get("has_more") is True
    ):
        lines.append(f"ادامه تاریخچه: /taskhistory {task_id} {next_cursor}")
    elif history is None:
        lines.append("تاریخچه رویدادها فعلاً در دسترس نیست.")
    return "\n".join(lines)


def _defer_task_watch(
    store: TaskWatchStore,
    watch: TaskWatch,
    now: int,
) -> None:
    """Persist a bounded retry deadline without logging task or owner identifiers."""
    try:
        store.defer(watch.task_id, watch.telegram_user_id, now)
    except TaskWatchError:
        LOGGER.warning("Telegram task-watch retry deadline could not be persisted")


async def _poll_task_watches(
    api: TelegramBotAPI,
    hub: HubClient,
    store: TaskWatchStore,
    *,
    now: int | None = None,
) -> None:
    """Poll due watches and retry transient failures with persisted backoff."""
    current_time = int(time.time()) if now is None else now
    watches = store.list_due(current_time)
    if not watches:
        return
    semaphore = asyncio.Semaphore(4)

    async def read_task(
        watch: TaskWatch,
    ) -> tuple[TaskWatch, dict[str, object] | None, int | None]:
        async with semaphore:
            try:
                task = await hub.get_task(watch.telegram_user_id, watch.task_id)
            except HubClientError as exc:
                return watch, None, exc.status_code if exc.status_code is not None else 0
            except Exception:  # noqa: BLE001 - one unavailable watch must not stop polling
                return watch, None, 0
        status = task.get("status") if isinstance(task, dict) else None
        if not isinstance(task, dict) or not isinstance(status, str) or status not in TASK_STATUSES:
            return watch, None, 0
        return watch, task, None

    results = await asyncio.gather(*(read_task(item) for item in watches))
    for watch, task, error_code in results:
        if error_code == 404:
            message = (
                "پایش یک وظیفه متوقف شد؛ وظیفه دیگر در دسترس نیست یا به این اتصال تعلق ندارد.\n"
                f"شناسه: {watch.task_id}"
            )
            try:
                await _send_response(api, watch.telegram_user_id, message)
            except TelegramAPIError:
                LOGGER.warning("Task-watch cleanup notification failed or has unknown outcome")
                _defer_task_watch(store, watch, current_time)
                continue
            try:
                store.remove(watch.task_id, watch.telegram_user_id)
            except TaskWatchError:
                LOGGER.warning("Task-watch cleanup state could not be persisted")
                _defer_task_watch(store, watch, current_time)
            continue

        if error_code is not None:
            LOGGER.warning("Hub task-watch lookup failed; retry scheduled")
            _defer_task_watch(store, watch, current_time)
            continue
        if not isinstance(task, dict):
            LOGGER.warning("Hub task-watch response was invalid; retry scheduled")
            _defer_task_watch(store, watch, current_time)
            continue
        status = task.get("status")
        if not isinstance(status, str) or status not in TASK_STATUSES:
            LOGGER.warning("Hub task-watch response had an invalid status; retry scheduled")
            _defer_task_watch(store, watch, current_time)
            continue
        if status == watch.last_status:
            if watch.retry_count:
                try:
                    store.clear_retry(watch.task_id, watch.telegram_user_id)
                except TaskWatchError:
                    LOGGER.warning("Task-watch retry state could not be cleared")
            continue

        history = None
        history_reader = getattr(hub, "get_task_history", None)
        if callable(history_reader):
            try:
                history = await history_reader(
                    watch.telegram_user_id, watch.task_id, limit=5
                )
            except Exception:  # noqa: BLE001 - history is optional; status delivery must continue
                LOGGER.warning("Task-watch history lookup failed; sending status-only progress")
        message = _format_task_progress(task, history, watch.task_id)
        try:
            await _send_response(api, watch.telegram_user_id, message)
        except TelegramAPIError:
            LOGGER.warning("Telegram task-watch notification failed or has unknown outcome")
            _defer_task_watch(store, watch, current_time)
            continue
        try:
            if status in TERMINAL_TASK_STATUSES:
                store.remove(watch.task_id, watch.telegram_user_id)
            else:
                store.update_status(watch.task_id, watch.telegram_user_id, status)
        except TaskWatchError:
            LOGGER.warning("Telegram task-watch checkpoint could not be persisted")
            _defer_task_watch(store, watch, current_time)




async def _run_pomodoro_scheduler(
    api: TelegramBotAPI,
    delivery_store: DeliveryStore,
    pomodoro_store: PomodoroStore,
    stop: asyncio.Event,
    *,
    interval_seconds: int = 5,
) -> None:
    """Complete due timers and send one idempotent, private completion notification."""
    while not stop.is_set():
        delay = interval_seconds
        try:
            due_sessions = pomodoro_store.complete_due(int(time.time()))
        except PomodoroError:
            LOGGER.error("Pomodoro state could not be read; completion checks will retry")
            due_sessions = ()
            delay = 15

        for session in due_sessions:
            try:
                outcome = await send_update_response(
                    api,
                    delivery_store,
                    update_id=session.notification_update_id,
                    chat_id=session.telegram_user_id,
                    response=(
                        f"🍅 زمان تمرکز {session.duration_minutes} دقیقه‌ای تمام شد. "
                        "می‌توانی کمی استراحت کنی یا یک دور تازه شروع کنی."
                    ),
                )
            except TelegramAPIError as exc:
                LOGGER.warning("Pomodoro completion notification was rejected; retry scheduled")
                delay = max(delay, exc.retry_after_seconds or 5)
                break
            except (DeliveryStoreError, PomodoroError):
                LOGGER.error("Pomodoro completion delivery state could not be persisted")
                delay = max(delay, 15)
                break

            target_state = (
                "sent"
                if outcome in {"delivered", "already_delivered"}
                else "quarantined"
            )
            try:
                pomodoro_store.set_notification_state(session.session_id, target_state)
            except PomodoroError:
                LOGGER.error("Pomodoro notification checkpoint could not be persisted")
                delay = max(delay, 15)
                break

        try:
            await asyncio.wait_for(stop.wait(), timeout=delay)
        except TimeoutError:
            pass


async def _run_reminder_scheduler(
    api: TelegramBotAPI,
    delivery_store: DeliveryStore,
    reminder_store: ReminderStore,
    stop: asyncio.Event,
    *,
    interval_seconds: int = 5,
) -> None:
    """Deliver due owner reminders through the durable Telegram outbox."""
    while not stop.is_set():
        delay = interval_seconds
        try:
            due_reminders = reminder_store.due(int(time.time()))
        except ReminderError:
            LOGGER.error("Reminder state could not be read; delivery checks will retry")
            due_reminders = ()
            delay = 15

        for reminder in due_reminders:
            try:
                outcome = await send_update_response(
                    api,
                    delivery_store,
                    update_id=reminder.notification_update_id,
                    chat_id=reminder.telegram_user_id,
                    response=(
                        "⏰ یادآور شما:\n"
                        f"{reminder.message}"
                    ),
                )
            except TelegramAPIError as exc:
                LOGGER.warning("Reminder delivery was rejected; retry scheduled")
                delay = max(delay, exc.retry_after_seconds or 5)
                break
            except (DeliveryStoreError, ReminderError):
                LOGGER.error("Reminder delivery state could not be persisted")
                delay = max(delay, 15)
                break

            try:
                if outcome in {"delivered", "already_delivered"}:
                    reminder_store.mark_sent(reminder.reminder_id)
                else:
                    reminder_store.mark_quarantined(reminder.reminder_id)
            except ReminderError:
                LOGGER.error("Reminder completion checkpoint could not be persisted")
                delay = max(delay, 15)
                break

        try:
            await asyncio.wait_for(stop.wait(), timeout=delay)
        except TimeoutError:
            pass


async def _owner_hub_command(
    text: str,
    *,
    telegram_user_id: int,
    update_id: int,
    hub: HubClient | None,
    settings: Settings,
    task_watches: TaskWatchStore | None = None,
    task_plans: TaskPlanStore | None = None,
    api: TelegramBotAPI | None = None,
    chat_id: int | None = None,
) -> str | None:
    parts = text.strip().split(maxsplit=1)
    command = parts[0].split("@", 1)[0].lower()
    argument = parts[1].strip() if len(parts) > 1 else ""

    if command == "/capabilities":
        if not argument or argument.lower() == "all":
            domain = None
        elif argument.lower() == "domains":
            return "دامنه‌های معتبر: " + "، ".join(CAPABILITY_DOMAINS)
        else:
            domain = argument.lower()
        try:
            return format_capability_catalogue(
                include_aliases=False,
                domain=domain,
                max_chars=3_800,
            )
        except ValueError:
            return "دامنه نامعتبر است. یکی از این موارد را وارد کن: " + "، ".join(CAPABILITY_DOMAINS)

    if command == "/doctor":
        if argument:
            return "روش استفاده: /doctor"
        from el_ai.doctor import collect_report, render_text

        return render_text(collect_report())

    if command == "/pairinfo":
        if argument:
            return "روش استفاده: /pairinfo"
        try:
            client_id = load_or_create_client_id(settings.state_dir)
        except InstanceIdentityError:
            return "شناسه پایدار این نصب EL_AI در دسترس نیست؛ اتصال انجام نشد."
        return (
            "اطلاعات جفت‌سازی امن EL_AI با HUB"
            f"\nTelegram ID: {telegram_user_id}"
            f"\nClient ID: {client_id}"
            "\nکد یک‌بارمصرف را فقط برای همین Telegram ID و Client ID در پنل HUB بساز."
        )

    if command == "/pair":
        if not settings.hub_integration_enabled:
            return "اتصال Hub غیرفعال است؛ برای فعال‌سازی، HUB_INTEGRATION_ENABLED=true را آگاهانه تنظیم کن."
        if hub is None:
            return "اتصال Hub آماده نیست؛ آدرس محلی Hub یا ذخیره‌ساز امن سیستم در دسترس نیست."
        if not argument:
            return "روش اتصال: /pair CODE — کد یک‌بارمصرف را از Hub محلی دریافت کن."
        try:
            result = await hub.pair(argument, telegram_user_id)
            return (
                "اتصال امن با Hub برقرار شد.\n"
                f"Client ID: {result['client_id']}\n"
                f"Scopes: {', '.join(result.get('scopes', []))}"
            )
        except HubClientError:
            return "اتصال انجام نشد؛ کد ممکن است نامعتبر یا منقضی شده باشد. هیچ اطلاعات محرمانه‌ای ثبت نشده است."

    if command not in {
        "/hub", "/tools", "/models", "/devices", "/deviceopen", "/devicestatus", "/agents", "/agent", "/tasks", "/todo", "/memory", "/context", "/note", "/notes", "/memoryentry", "/memoryapprove", "/memorydream", "/memorycheck", "/task", "/taskstatus", "/taskprogress", "/taskplan", "/intent", "/agentplan", "/taskplanrun", "/taskplans", "/taskplanstatus", "/taskplanwatch", "/taskplancancel", "/taskplanpause", "/taskplanresume", "/taskplanspauseall", "/taskplansresumeall", "/taskplanevaluate", "/taskplanaccept", "/taskplanreject", "/taskresult", "/taskcancel",
        "/taskhistory", "/taskwatch", "/taskunwatch", "/taskwatches",
        "/videoproviders", "/videoroute", "/videohistory", "/videostatus", "/videocancel",
        "/videodrafts", "/videorenders", "/videorendercheck", "/videorender", "/videorenderstatus",
        "/videorenderdownload", "/videorendercancel",
    "/videoscenes", "/videoscenestatus", "/videoscenecancel",
    "/videoscenehistory", "/videosceneexport", "/openmontage", "/openmontageimport",
    }:
        return None
    if command in {"/taskplanspauseall", "/taskplansresumeall"}:
        if task_plans is None:
            return "ذخیره‌سازی طرح وظایف در دسترس نیست؛ هیچ تغییری انجام نشد."
        if argument.upper() != "CONFIRM":
            return (
                "برای مکث همهٔ طرح‌های مالک، دستور دقیق را با تأیید بفرست: "
                "/taskplanspauseall CONFIRM"
                if command == "/taskplanspauseall"
                else "برای ادامهٔ همهٔ طرح‌های مالک، دستور دقیق را با تأیید بفرست: /taskplansresumeall CONFIRM"
            )
        try:
            paused = command == "/taskplanspauseall"
            changed = task_plans.set_all_paused(telegram_user_id, paused)
        except (TaskPlanError, ValueError):
            return "تغییر وضعیت طرح‌ها ذخیره نشد؛ هیچ مرحلهٔ جدیدی ارسال نشد."
        if paused:
            return (
                f"کلید توقف طرح‌ها فعال شد؛ {changed} طرح مکث شد. "
                "مرحله‌های جدید از این ربات به Hub ارسال نمی‌شوند. "
                "وظایفی که قبلاً به Hub تحویل شده‌اند ادامه دارند و با این دستور متوقف نمی‌شوند."
            )
        return (
            f"کلید توقف غیرفعال شد؛ {changed} طرح از مکث خارج شد. "
            "ارسال مرحله‌های آماده در چرخهٔ بعدی هماهنگ‌ساز از سر گرفته می‌شود."
        )

    if not settings.hub_integration_enabled:
        return "اتصال Hub هنوز در تنظیمات این اجرا فعال نشده است."
    if hub is None:
        return "ذخیره‌ساز امن سیستم یا آدرس Hub در دسترس نیست."
    try:
        if command == "/hub":
            return _format_result(await hub.status(telegram_user_id))
        if command == "/models":
            if argument:
                return "این دستور بدون آرگومان اجرا می‌شود: /models"
            try:
                catalog = await hub.list_models(telegram_user_id)
            except HubClientError as exc:
                if exc.status_code == 403:
                    return (
                        "مجوز models:read برای این اتصال فعال نیست؛ مالک باید آن را جداگانه "
                        "در پنل Hub اعطا کند. این مجوز مستقل از tools:read است."
                    )
                raise

            models = catalog.get("models")
            if (
                catalog.get("contract_version") != "telegram_model_catalog.v1"
                or not isinstance(models, list)
                or len(models) > 50
                or type(catalog.get("count")) is not int
                or catalog.get("count") != len(models)
                or catalog.get("health_probes_performed") is not False
                or catalog.get("inference_started") is not False
                or catalog.get("selection_changed") is not False
            ):
                return "پاسخ کاتالوگ مدل از Hub معتبر نیست؛ هیچ مدلی اجرا یا انتخاب نشد."

            validated_models = []
            for item in models:
                if not isinstance(item, dict):
                    return "پاسخ کاتالوگ مدل از Hub معتبر نیست؛ هیچ مدلی اجرا یا انتخاب نشد."
                provider = item.get("provider")
                model = item.get("model")
                capabilities = item.get("capabilities")
                local = item.get("local")
                priority = item.get("priority")
                available = item.get("declared_available")
                if (
                    not isinstance(provider, str) or not provider.strip() or len(provider) > 64
                    or any(ord(char) < 32 or ord(char) == 127 for char in provider)
                    or not isinstance(model, str) or not model.strip() or len(model) > 128
                    or any(ord(char) < 32 or ord(char) == 127 for char in model)
                    or not isinstance(capabilities, dict)
                    or set(capabilities) != {"text", "vision", "audio", "tool_calling"}
                    or not all(type(value) is bool for value in capabilities.values())
                    or not isinstance(local, bool)
                    or isinstance(priority, bool) or not isinstance(priority, int)
                    or not isinstance(available, bool)
                ):
                    return "پاسخ کاتالوگ مدل از Hub معتبر نیست؛ هیچ مدلی اجرا یا انتخاب نشد."
                validated_models.append((provider, model, capabilities, local, priority, available))

            lines = [
                "مدل‌ها و ارائه‌دهندگان پیکربندی‌شده در Hub",
                "فقط اطلاعات پیکربندی نمایش داده می‌شود؛ سلامت‌سنجی، انتخاب یا اجرای مدل انجام نشده است.",
            ]
            capability_labels = {
                "text": "متن",
                "vision": "تصویر",
                "audio": "صوت",
                "tool_calling": "فراخوانی ابزار",
            }
            shown_models = validated_models[:10]
            for provider, model, capabilities, local, priority, available in shown_models:
                enabled = [
                    label for key, label in capability_labels.items()
                    if capabilities[key] is True
                ]
                location = "محلی" if local else "راه‌دور"
                status = "فعال طبق پیکربندی" if available else "ثبت‌شده، اما غیرفعال"
                lines.append(
                    f"{provider}/{model} · {location} · {status}\n"
                    f"قابلیت‌ها: {', '.join(enabled) if enabled else 'اعلام نشده'}"
                    f" · اولویت: {priority}"
                )
            shown = len(shown_models)
            if shown == 0:
                lines.append("در حال حاضر مدل پیکربندی‌شده‌ای برای نمایش وجود ندارد.")
            if len(validated_models) > shown:
                lines.append(f"نمایش {shown} مدل از {len(validated_models)} مدل.")
            return "\n".join(lines)
        if command == "/agents":
            if argument:
                return "این دستور بدون آرگومان اجرا می‌شود: /agents"
            try:
                catalog = await hub.list_agents(telegram_user_id)
            except HubClientError as exc:
                if exc.status_code == 403:
                    return "مجوز agents:read برای این اتصال فعال نیست؛ مالک باید آن را جداگانه در پنل HUB اعطا کند."
                raise
            agents = catalog.get("agents")
            count = catalog.get("count")
            if (
                catalog.get("contract_version") != "telegram_agent_registry.v1"
                or catalog.get("instructions_exposed") is not False
                or catalog.get("execution_authorized") is not False
                or not isinstance(agents, list)
                or len(agents) > 20
                or type(count) is not int
                or count != len(agents)
            ):
                return "پاسخ فهرست Agentها از HUB معتبر نیست."
            lines = [
                "متخصصان ثبت‌شده در HUB",
                "فقط نام و توضیح عمومی نمایش داده می‌شود؛ دستورهای داخلی و مجوز اجرا افشا نمی‌شوند.",
            ]
            for item in agents[:8]:
                if not isinstance(item, dict):
                    return "پاسخ فهرست Agentها از HUB معتبر نیست."
                name = item.get("name")
                description = item.get("description")
                version = item.get("version")
                allowed_tools = item.get("allowed_tools")
                max_turns = item.get("max_turns")
                digest = item.get("profile_digest")
                if (
                    not isinstance(name, str) or not re.fullmatch(r"[a-z][a-z0-9_.-]{0,63}", name)
                    or not isinstance(description, str) or not 1 <= len(description) <= 200
                    or type(version) is not int or version < 1
                    or not isinstance(allowed_tools, list) or len(allowed_tools) > 10
                    or not all(
                        isinstance(tool, str)
                        and re.fullmatch(r"[a-z][a-z0-9_.-]{0,63}", tool)
                        for tool in allowed_tools
                    )
                    or "instructions" in item
                    or type(max_turns) is not int or not 1 <= max_turns <= 3
                    or not isinstance(digest, str) or not re.fullmatch(r"[a-f0-9]{64}", digest)
                ):
                    return "پاسخ فهرست Agentها از HUB معتبر نیست."
                lines.append(
                    f"\n{name} · نسخه {version} · حداکثر {max_turns} گام\n"
                    f"{description}\n"
                    f"ابزارهای تعریف‌شده: {', '.join(allowed_tools) if allowed_tools else 'بدون ابزار'}"
                )
            if not agents:
                lines.append("\nهیچ متخصصی در رجیستری HUB ثبت نشده است.")
            elif len(agents) > 8:
                lines.append(f"\nنمایش ۸ متخصص از {count} متخصص.")
            lines.append("\nبرای اجرای محدود و محلی از /agent GOAL استفاده کن؛ مجوز agents:run جداگانه لازم است.")
            return "\n".join(lines)

        if command == "/agent":
            if not argument:
                return "روش استفاده: /agent هدف موردنظر — اجرای Agent فقط محلی، محدود و بدون دسترسی به حافظه خصوصی است."
            if len(argument) > 1_000:
                return "هدف Agent حداکثر باید ۱۰۰۰ نویسه باشد."
            try:
                result = await hub.run_agent(telegram_user_id, argument)
            except ValueError:
                return "درخواست Agent از محدوده‌های مجاز خارج است؛ هیچ اجرا یا اثر خارجی انجام نشد."
            except HubClientError as exc:
                if exc.status_code == 403:
                    return "مجوز agents:run فعال نیست؛ مالک باید آن را جداگانه در HUB اعطا کند. این مجوز به‌تنهایی دسترسی حافظه نمی‌دهد."
                if exc.status_code == 503:
                    return "استنتاج محلی HUB در دسترس نیست؛ اجرای راه‌دور یا جایگزین ابری انجام نشد."
                raise
            permitted_tools = result.get("permitted_tools")
            context_sources = result.get("context_sources")
            context_count = result.get("context_passage_count")
            turns = result.get("turns")
            tool_calls = result.get("tool_calls")
            delegations = result.get("delegations")
            if (
                result.get("contract_version") != "telegram_agent_run.v1"
                or result.get("external_side_effects_performed") is not False
                or permitted_tools != ["text.echo"]
                or not isinstance(context_sources, list) or context_sources
                or type(context_count) is not int or context_count != 0
                or type(turns) is not int or not 0 <= turns <= 3
                or type(tool_calls) is not int or not 0 <= tool_calls <= 1
                or type(delegations) is not int or not 0 <= delegations <= 2
            ):
                return "پاسخ اجرای Agent از HUB با قرارداد امنیتی سازگار نیست؛ خروجی نمایش داده نشد."
            if result.get("status") != "completed":
                error_code = result.get("error_code")
                safe_code = (
                    error_code
                    if isinstance(error_code, str)
                    and re.fullmatch(r"[a-z][a-z0-9_]{0,79}", error_code)
                    else "unknown"
                )
                status = result.get("status")
                safe_status = status[:40] if isinstance(status, str) else "unknown"
                return f"اجرای Agent کامل نشد. وضعیت: {safe_status} · کد: {safe_code}"
            answer = result.get("answer")
            if not isinstance(answer, str) or not answer.strip() or len(answer) > 4_000:
                return "HUB پاسخ نهایی معتبری از Agent برنگرداند."
            provider = result.get("provider")
            model = result.get("model")
            model_label = (
                f"\nمدل محلی: {provider}/{model}"
                if (
                    isinstance(provider, str) and len(provider) <= 64
                    and isinstance(model, str) and len(model) <= 128
                )
                else ""
            )
            return (
                f"پاسخ Agent محلی:\n\n{answer.strip()}{model_label}\n\n"
                f"مصرف: {turns} گام · {tool_calls} فراخوانی ابزار · {delegations} واگذاری"
            )

        if command == "/tools":
            if argument:
                return "این دستور بدون آرگومان اجرا می‌شود: /tools"
            try:
                catalog = await hub.list_tools(telegram_user_id)
            except HubClientError as exc:
                if exc.status_code == 403:
                    return "مجوز tools:read برای این اتصال فعال نیست؛ مالک باید آن را جداگانه در پنل Hub اعطا کند."
                raise
            tools = catalog.get("tools")
            if not isinstance(tools, list):
                return "پاسخ کاتالوگ ابزار از Hub معتبر نیست."
            lines = [
                "کاتالوگ ابزارهای ثبت‌شده در Hub",
                "فقط اطلاعات و سطح ریسک نمایش داده می‌شود؛ هیچ ابزاری با این دستور اجرا نمی‌شود.",
            ]
            shown = 0
            for item in tools:
                if not isinstance(item, dict):
                    continue
                name = item.get("name")
                description = item.get("description")
                risk = item.get("risk_class")
                permissions = item.get("required_permissions")
                external = item.get("external_side_effect")
                replay = item.get("replay_safety")
                if not isinstance(name, str) or not isinstance(description, str):
                    continue
                if not isinstance(risk, str) or not isinstance(permissions, list):
                    continue
                permission_text = ", ".join(
                    value for value in permissions if isinstance(value, str)
                ) or "بدون مجوز اضافی"
                side_effect_text = "دارای اثر خارجی" if external is True else "بدون اثر خارجی"
                replay_text = "ایمن برای تکرار" if replay == "retry_safe" else "نیازمند تطبیق پس از اجرا"
                lines.append(
                    f"\n{name} · ریسک: {risk}\n"
                    f"{description[:120]}\n"
                    f"مجوز: {permission_text[:80]} | {side_effect_text} | {replay_text}"
                )
                shown += 1
                if shown >= 8:
                    break
            if shown == 0:
                lines.append("\nدر حال حاضر ابزاری در کاتالوگ ثبت نشده است.")
            if len(tools) > shown:
                lines.append(f"\nنمایش {shown} ابزار از {len(tools)} ابزار.")
            lines.append("\nاجرای ابزار، مجوزها و تأییدهای لازم مسیر جداگانه دارند.")
            return "".join(lines)
        if command == "/devices":
            if argument:
                return "این دستور بدون آرگومان است: /devices"
            try:
                result = await hub.list_devices(telegram_user_id)
            except HubClientError as exc:
                if exc.status_code == 403:
                    return (
                        "مجوز devices:read برای ربات فعال نیست یا مالک هنوز device.registry.read را در HUB صادر نکرده است. "
                        "این دو مجوز مستقل‌اند و باید جداگانه فعال شوند."
                    )
                raise
            devices = result.get("devices")
            count = result.get("count")
            if (
                result.get("contract_version") != "telegram_device_registry.v1"
                or not isinstance(devices, list)
                or len(devices) > 100
                or type(count) is not int
                or count != len(devices)
            ):
                return "پاسخ فهرست دستگاه‌ها از HUB معتبر نیست."
            lines = [
                "دستگاه‌های جفت‌شده با HUB",
                "فقط فراداده نمایش داده می‌شود؛ هیچ فرمانی روی دستگاه اجرا نشده است.",
            ]
            for item in devices[:10]:
                if not isinstance(item, dict):
                    return "پاسخ فهرست دستگاه‌ها از HUB معتبر نیست."
                device_id = item.get("device_id")
                platform = item.get("platform")
                label = item.get("label")
                status = item.get("status")
                runtime = item.get("runtime_state")
                scopes = item.get("granted_scopes")
                if (
                    not isinstance(device_id, str)
                    or len(device_id) != 36
                    or not isinstance(platform, str)
                    or platform not in {"windows", "android", "browser"}
                    or not isinstance(label, str)
                    or not 1 <= len(label) <= 64
                    or not isinstance(status, str)
                    or status not in {"active", "revoked"}
                    or not isinstance(runtime, str)
                    or runtime not in {"unknown", "ready", "busy", "degraded"}
                    or not isinstance(scopes, list)
                    or len(scopes) > 8
                    or not all(isinstance(scope, str) and len(scope) <= 80 for scope in scopes)
                ):
                    return "پاسخ فهرست دستگاه‌ها از HUB معتبر نیست."
                lines.append(
                    f"\n{label} · {platform} · {status} · runtime: {runtime}"
                    f"\nDevice ID: {device_id}"
                    f"\nScope: {', '.join(scopes) if scopes else 'بدون Scope'}"
                )
            if not devices:
                lines.append("\nهیچ دستگاهی با این حساب جفت نشده است.")
            elif len(devices) > 10:
                lines.append(f"\nنمایش ۱۰ دستگاه از {count} دستگاه.")
            return "\n".join(lines)

        if command == "/deviceopen":
            parts = argument.split()
            if len(parts) != 2:
                return (
                    "روش استفاده: /deviceopen DEVICE_UUID APP\n"
                    "برنامه‌های مجاز: notepad، calculator، explorer، browser، chatgpt\n"
                    "ابتدا /devices را اجرا کن تا شناسه دستگاه را ببینی."
                )
            raw_device_id, app = parts[0], parts[1].lower()
            try:
                canonical_device_id = str(UUID(raw_device_id))
            except (ValueError, TypeError, AttributeError):
                return "شناسه دستگاه معتبر نیست؛ شناسه را از خروجی /devices کپی کن."
            allowed_apps = {"notepad", "calculator", "explorer", "browser", "chatgpt"}
            if app not in allowed_apps:
                return "نام برنامه مجاز نیست. گزینه‌ها: notepad، calculator، explorer، browser، chatgpt"
            idempotency_key = str(uuid5(
                NAMESPACE_URL,
                f"mr-siavash-el-ai-device-open:{telegram_user_id}:{update_id}:{canonical_device_id}:{app}",
            ))
            try:
                result = await hub.submit_device_app_launch(
                    telegram_user_id, canonical_device_id, app, idempotency_key
                )
            except ValueError:
                return "درخواست اجرای برنامه معتبر نیست؛ هیچ کاری به دستگاه ارسال نشد."
            except HubClientError as exc:
                if exc.status_code == 403:
                    return (
                        "مجوز کافی برای این درخواست وجود ندارد. اتصال تلگرام باید devices:run داشته باشد و مالک در HUB "
                        "مجوزهای device.registry.read و device.app_launch را صادر کند؛ دستگاه هم باید app.launch داشته باشد."
                    )
                if exc.status_code == 404:
                    return "دستگاه فعال پیدا نشد؛ وضعیت جفت‌سازی را با /devices بررسی کن."
                if exc.status_code == 409:
                    return "صف دستگاه با درخواست دیگری تعارض دارد؛ وضعیت را بررسی کن و درخواست را بی‌دلیل تکرار نکن."
                if exc.status_code == 422:
                    return "HUB درخواست اجرای برنامه را نپذیرفت؛ محدودیت‌های دستگاه یا زمان‌بندی را بررسی کن."
                raise
            task = result.get("task")
            if (
                result.get("contract_version") != "telegram_device_task.v1"
                or not isinstance(task, dict)
                or result.get("idempotent_replay") not in {True, False}
                or task.get("action") != "app.launch"
                or task.get("app") != app
                or task.get("status") not in {
                    "queued", "claimed", "reported_succeeded", "reported_failed",
                    "cancelled", "expired", "unknown_outcome",
                }
                or not isinstance(task.get("task_id"), str)
                or not isinstance(task.get("device_id"), str)
            ):
                return "پاسخ ثبت وظیفه دستگاه از HUB معتبر نیست."
            return (
                f"درخواست اجرای {app} در صف HUB ثبت شد.\n"
                f"Task ID: {task['task_id']}\n"
                f"وضعیت فعلی: {task['status']}\n"
                f"تکرار idempotent: {'بله' if result['idempotent_replay'] else 'خیر'}\n"
                "ثبت در صف به معنی اجرای برنامه نیست؛ برای نتیجه از /devicestatus DEVICE_UUID TASK_UUID استفاده کن."
            )

        if command == "/devicestatus":
            parts = argument.split()
            if len(parts) != 2:
                return "روش استفاده: /devicestatus DEVICE_UUID TASK_UUID"
            try:
                device_id, task_id = str(UUID(parts[0])), str(UUID(parts[1]))
                result = await hub.get_device_task(telegram_user_id, device_id, task_id)
            except ValueError:
                return "شناسه دستگاه یا وظیفه معتبر نیست؛ هر دو باید UUID باشند."
            except HubClientError as exc:
                if exc.status_code == 403:
                    return "مجوز devices:read یا مجوز مالک device.registry.read فعال نیست."
                if exc.status_code == 404:
                    return "وظیفه دستگاه پیدا نشد یا متعلق به دستگاه/مالک دیگری است."
                raise
            if (
                result.get("task_id") != task_id
                or result.get("device_id") != device_id
                or result.get("action") != "app.launch"
                or result.get("status") not in {
                    "queued", "claimed", "reported_succeeded", "reported_failed",
                    "cancelled", "expired", "unknown_outcome",
                }
                or result.get("app") not in {"notepad", "calculator", "explorer", "browser", "chatgpt"}
            ):
                return "پاسخ وضعیت وظیفه دستگاه از HUB معتبر نیست."
            verified = result.get("outcome_verified")
            verification_text = (
                "HUB هنوز تأیید مستقل نتیجه را گزارش نکرده است."
                if verified is not True
                else "نتیجه از دستگاه گزارش شده است؛ این پرچم به معنی راستی‌آزمایی مستقل نیست."
            )
            return (
                f"وضعیت وظیفه دستگاه\nبرنامه: {result['app']}\n"
                f"وضعیت: {result['status']}\n{verification_text}"
            )

        if command == "/tasks":
            parts = argument.split(maxsplit=1)
            status_filter = parts[0] if parts and parts[0] in TASK_STATUSES else None
            cursor = parts[1] if status_filter and len(parts) > 1 else (
                None if status_filter else (argument or None)
            )
            try:
                result = await hub.list_tasks(
                    telegram_user_id,
                    cursor=cursor,
                    limit=20,
                    status=status_filter,
                )
            except ValueError:
                return "فیلتر وضعیت یا نشانگر صفحهٔ وظایف نامعتبر است؛ /tasks را بدون شناسه اجرا کن."
            next_cursor = result.get("next_cursor")
            visible = {key: value for key, value in result.items() if key != "next_cursor"}
            rendered = _format_result(visible)
            if result.get("has_more") and isinstance(next_cursor, str) and next_cursor:
                next_command = "/tasks" + (f" {status_filter}" if status_filter else "") + f" {next_cursor}"
                return rendered + f"\n\nصفحه بعد: {next_command}"
            return rendered
        if command == "/todo":
            if not argument:
                return (
                    "روش استفاده:\n"
                    "/todo add [low|normal|high|urgent] | عنوان | [DEADLINE_ISO]\n"
                    "/todo list [all|queued|succeeded|cancelled]\n"
                    "/todo done TODO_ID\n"
                    "/todo cancel TODO_ID"
                )
            parts = argument.split(maxsplit=1)
            action = parts[0].lower()
            tail = parts[1].strip() if len(parts) > 1 else ""
            if action == "add":
                segments = [part.strip() for part in tail.split("|", 2)]
                if len(segments) < 2:
                    return "روش استفاده: /todo add [priority] | عنوان کار | [DEADLINE_ISO]"
                header, title = segments[0], segments[1]
                header_parts = header.split()
                priority = "normal"
                if len(header_parts) > 1:
                    return "اولویت باید فقط یکی از low، normal، high یا urgent باشد."
                if header_parts:
                    priority = header_parts[0].lower()
                if priority not in {"low", "normal", "high", "urgent"}:
                    return "اولویت نامعتبر است؛ گزینه‌ها: low، normal، high، urgent."
                if not title or len(title) > 500:
                    return "عنوان کار باید بین ۱ تا ۵۰۰ نویسه باشد."
                deadline_at = segments[2] if len(segments) == 3 and segments[2] else None
                try:
                    result = await hub.create_todo(
                        telegram_user_id,
                        title=title,
                        priority=priority,
                        deadline_at=deadline_at,
                        idempotency_key=f"telegram-update-{update_id}",
                    )
                except ValueError:
                    return "زمان سررسید باید ISO-8601 همراه با timezone باشد؛ مانند 2026-12-01T18:00:00+04:00."
                except HubClientError as exc:
                    if exc.status_code == 403:
                        return "مجوز tasks:create برای این اتصال فعال نیست."
                    if exc.status_code == 409:
                        return "این شناسهٔ به‌روزرسانی قبلاً برای Todo دیگری استفاده شده؛ مورد تکراری ساخته نشد."
                    if exc.status_code == 422:
                        return "Hub ورودی Todo را نپذیرفت؛ عنوان و زمان سررسید را بررسی کن."
                    raise
                task_id = result.get("task_id", "نامشخص")
                state = (
                    "Todo قبلاً ثبت شده بود؛ مورد تکراری ساخته نشد."
                    if result.get("created") is False
                    else "Todo در فهرست شخصی ثبت شد."
                )
                return (
                    f"{state}\n"
                    f"شناسه: {task_id}\n"
                    f"اولویت: {result.get('priority', priority)}\n"
                    f"عنوان: {result.get('description', title)}"
                )
            if action == "list":
                selected = tail.lower() if tail else "queued"
                status_filter = None if selected == "all" else selected
                if status_filter is not None and status_filter not in {"queued", "succeeded", "cancelled"}:
                    return "فیلتر باید all، queued، succeeded یا cancelled باشد."
                try:
                    result = await hub.list_todos(telegram_user_id, limit=50, status=status_filter)
                except HubClientError as exc:
                    if exc.status_code == 403:
                        return "مجوز tasks:read برای این اتصال فعال نیست."
                    raise
                todos = result.get("todos")
                if not isinstance(todos, list):
                    return "پاسخ فهرست Todo از Hub معتبر نیست."
                if not todos:
                    return "در این فیلتر Todoای وجود ندارد."
                labels = {
                    "queued": "باز",
                    "succeeded": "انجام‌شده",
                    "cancelled": "لغوشده",
                    "running": "در حال اجرا",
                }
                lines = [f"Todoها ({len(todos)} مورد):"]
                for item in todos:
                    if not isinstance(item, dict):
                        continue
                    status_label = labels.get(item.get("status"), str(item.get("status", "نامشخص")))
                    lines.append(
                        f"• {item.get('task_id', 'بدون شناسه')} | {status_label} | "
                        f"{str(item.get('description', ''))[:180]}"
                    )
                return "\n".join(lines)
            if action in {"done", "cancel"}:
                if not tail:
                    return "شناسهٔ Todo را وارد کن."
                try:
                    todo_id = str(UUID(tail))
                except ValueError:
                    return "شناسه Todo باید UUID معتبر باشد."
                try:
                    result = (
                        await hub.complete_todo(telegram_user_id, todo_id)
                        if action == "done"
                        else await hub.cancel_todo(telegram_user_id, todo_id)
                    )
                except HubClientError as exc:
                    if exc.status_code == 403:
                        return "مجوز tasks:manage برای تکمیل یا لغو Todo فعال نیست."
                    if exc.status_code == 404:
                        return "Todo پیدا نشد یا متعلق به این اتصال نیست."
                    if exc.status_code == 409:
                        return "این Todo دیگر باز نیست؛ فهرست را تازه کن."
                    raise
                changed = result.get("changed") is True
                action_label = "انجام شد" if action == "done" else "لغو شد"
                if not changed:
                    return "این Todo قبلاً در همین وضعیت قرار گرفته است."
                return f"Todo {action_label}: {todo_id}"
            return "عملیات نامعتبر است؛ از add، list، done یا cancel استفاده کن."
        if command == "/note":
            if "|" not in argument:
                return "روش استفاده: /note برچسب‌ها | متن یادداشت"
            category, content = (part.strip() for part in argument.split("|", 1))
            if not category or len(category) > 80:
                return "برچسب‌ها باید بین ۱ تا ۸۰ نویسه باشند."
            if not content or len(content) > 2000:
                return "متن یادداشت باید بین ۱ تا ۲۰۰۰ نویسه باشد."
            try:
                result = await hub.create_memory(
                    telegram_user_id,
                    category=category,
                    content=content,
                    idempotency_key=f"telegram-update-{update_id}",
                )
            except HubClientError as exc:
                if exc.status_code == 403:
                    return "مجوز memory:write برای این اتصال فعال نیست؛ آن را در تنظیمات pairing مجاز کن."
                if exc.status_code == 409:
                    return "کلید این به‌روزرسانی قبلاً برای محتوای دیگری استفاده شده؛ یادداشت جدیدی ساخته نشد."
                if exc.status_code == 422:
                    return "Hub متن یا دسته‌بندی یادداشت را نپذیرفت؛ ورودی را کوتاه‌تر و بدون اطلاعات محرمانه بفرست."
                raise
            state = "قبلاً ذخیره شده بود؛ نسخهٔ تکراری ساخته نشد." if result.get("replayed") is True else "یادداشت در حافظهٔ خصوصی Hub ذخیره شد."
            return (
                f"{state}\n"
                f"شناسه: {result.get('memory_id', 'نامشخص')}\n"
                f"دسته: {result.get('category', category)}"
            )
        if command == "/notes":
            if not argument:
                limit = 20
            else:
                try:
                    limit = int(argument)
                except ValueError:
                    return "روش استفاده: /notes [1 تا ۵۰]"
                if not 1 <= limit <= 50:
                    return "تعداد باید بین ۱ تا ۵۰ باشد."
            try:
                result = await hub.list_memory(telegram_user_id, limit=limit)
            except HubClientError as exc:
                if exc.status_code == 403:
                    return "مجوز memory:search برای این اتصال فعال نیست."
                raise
            entries = result.get("entries")
            if not isinstance(entries, list):
                return "پاسخ فهرست یادداشت‌ها از Hub معتبر نیست."
            if not entries:
                return "هنوز یادداشتی در حافظهٔ خصوصی ذخیره نشده است."
            lines = [f"یادداشت‌های اخیر ({len(entries)} مورد):"]
            for item in entries:
                if not isinstance(item, dict):
                    continue
                lines.append(
                    f"• {item.get('memory_id', 'بدون شناسه')} | "
                    f"{item.get('category', 'بدون برچسب')} | "
                    f"{str(item.get('content', ''))[:220]}"
                )
            return "\n".join(lines)
        if command == "/memory":
            if not argument:
                return "روش استفاده: /memory عبارت جست‌وجو"
            return _format_result(await hub.search_memory(telegram_user_id, argument[:200]))
        if command == "/context":
            if not argument:
                return "روش استفاده: /context پرسش یا موضوع برای بازیابی حافظه و دانش خصوصی"
            if len(argument) > 200:
                return "عبارت جست‌وجو باید حداکثر ۲۰۰ نویسه باشد."
            try:
                result = await hub.assemble_context(telegram_user_id, argument)
                return render_context_preview(result)
            except HubClientError as exc:
                if exc.status_code == 403:
                    return "مجوز مستقل context:assemble برای این اتصال فعال نیست؛ مالک باید آن را در پنل HUB اعطا کند."
                if exc.status_code == 422:
                    return "عبارت یا فیلترهای بازیابی معتبر نیستند."
                raise
            except ContextPreviewError:
                return "پاسخ بازیابی HUB با قرارداد امنیتی مورد انتظار سازگار نبود؛ محتوا نمایش داده نشد."
        if command == "/memoryentry":
            if not argument:
                return "روش استفاده: /memoryentry MEMORY_ID"
            try:
                memory_id = str(UUID(argument))
            except ValueError:
                return "شناسه یادداشت باید یک UUID معتبر باشد."
            try:
                return _format_result(await hub.get_memory_entry(telegram_user_id, memory_id))
            except HubClientError as exc:
                if exc.status_code == 404:
                    return "یادداشت پیدا نشد یا منقضی شده است."
                raise
        if command == "/memoryapprove":
            if not argument:
                return "روش استفاده: /memoryapprove MEMORY_ID — فقط پس از بازبینی یادداشت"
            try:
                memory_id = str(UUID(argument))
            except ValueError:
                return "شناسه یادداشت باید یک UUID معتبر باشد."
            try:
                result = await hub.approve_memory_entry(telegram_user_id, memory_id)
            except HubClientError as exc:
                if exc.status_code == 403:
                    return "مجوز memory:write برای این اتصال فعال نیست؛ مالک باید آن را جداگانه در پنل Hub اعطا کند."
                if exc.status_code == 404:
                    return "یادداشت پیدا نشد یا منقضی شده است."
                raise
            return (
                "یادداشت با تأیید صریح مالک علامت‌گذاری شد."
                if result.get("changed") is True
                else "این یادداشت قبلاً تأیید شده است."
            )
        if command == "/memorydream":
            if argument:
                return "این دستور فعلاً بدون آرگومان اجرا می‌شود: /memorydream"
            return _format_result(
                await hub.preview_memory_dream(telegram_user_id, limit=100)
            )
        if command == "/memorycheck":
            if argument:
                return "این دستور فعلاً بدون آرگومان اجرا می‌شود: /memorycheck"
            return _format_result(
                await hub.preview_memory_validation(telegram_user_id, limit=100)
            )
        if command == "/task":
            if "|" not in argument:
                return "روش استفاده: /task task.type | توضیح وظیفه"
            task_type, description = (part.strip() for part in argument.split("|", 1))
            if not task_type:
                return "نوع وظیفه خالی است."
            return _format_result(
                await hub.create_task(
                    telegram_user_id,
                    task_type[:80],
                    description[:500],
                    idempotency_key=f"telegram-update-{update_id}",
                )
            )
        if command == "/intent":
            if not argument:
                return "روش استفاده: /intent [local|remote] هدفی که می‌خواهی تحلیل شود"
            options = argument.split(maxsplit=1)
            provider_mode = "local"
            if options and options[0].lower() in {"local", "remote"}:
                provider_mode = options[0].lower()
                goal = options[1].strip() if len(options) > 1 else ""
            else:
                goal = argument
            if not goal:
                return "هدف خالی است؛ روش استفاده: /intent [local|remote] GOAL"
            if len(goal) > 1_000:
                return "هدف حداکثر ۱۰۰۰ نویسه است؛ متن را کوتاه‌تر کن."
            try:
                preflight = await hub.analyze_goal(telegram_user_id, goal)
                result = await hub.preview_agent_plan(
                    telegram_user_id,
                    goal,
                    provider_mode=provider_mode,
                )
                return render_intent_review(preflight, result, provider_mode=provider_mode)
            except HubClientError as exc:
                if exc.status_code == 403:
                    return "مجوز tasks:create برای پیش‌نمایش GPI/AWI فعال نیست؛ مالک باید آن را در پنل Hub اعطا کند."
                if exc.status_code == 429:
                    return "سهمیهٔ ارائه‌دهنده موقتاً پر شده است؛ بعداً دوباره تلاش کن."
                if exc.status_code == 422:
                    return "هدف با سیاست برنامه‌ریزی HUB سازگار نیست و پیش‌نمایش رد شد."
                if exc.status_code == 503:
                    return "ارائه‌دهندهٔ انتخاب‌شده در HUB در دسترس نیست؛ حالت local به مدل محلی فعال نیاز دارد."
                if exc.status_code == 502:
                    return "HUB نتوانست قرارداد معتبر GPI/AWI بسازد؛ هدف را دقیق‌تر کن."
                if exc.status_code in {404, 405}:
                    return "نسخهٔ HUB از قرارداد پیش‌بررسی قطعی هدف پشتیبانی نمی‌کند؛ ابتدا HUB را به‌روزرسانی کن. هیچ برنامه‌ای ساخته یا اجرا نشد."
                raise
            except IntentPreviewError:
                return "پاسخ تحلیل HUB با قرارداد امن GPI/AWI سازگار نبود؛ هیچ برنامه‌ای ذخیره یا اجرا نشد."
        if command == "/agentplan":
            if task_plans is None:
                return "ذخیره‌سازی طرح وظایف در دسترس نیست."
            if "|" not in argument:
                return "روش استفاده: /agentplan [local|remote] task.type | هدفی که باید به مراحل اجرایی تبدیل شود"
            header, goal = (part.strip() for part in argument.split("|", 1))
            options = header.split()
            provider_mode = "local"
            if options and options[0].lower() in {"local", "remote"}:
                provider_mode = options.pop(0).lower()
            if len(options) != 1 or not goal:
                return "روش استفاده: /agentplan [local|remote] task.type | هدف"
            if len(goal) > 1_000:
                return "هدف طرح حداکثر ۱۰۰۰ نویسه است؛ متن را کوتاه‌تر کن."
            task_type = options[0]
            persisted_plan_creator = getattr(hub, "create_persisted_agent_plan", None)
            try:
                if callable(persisted_plan_creator):
                    result = await persisted_plan_creator(
                        telegram_user_id,
                        goal,
                        provider_mode=provider_mode,
                        expires_in_seconds=900,
                    )
                else:
                    # Compatibility for injected legacy Hub adapters and older test doubles.
                    result = await hub.preview_agent_plan(
                        telegram_user_id,
                        goal,
                        provider_mode=provider_mode,
                    )
            except HubClientError as exc:
                if exc.status_code == 403:
                    return "مجوز tasks:create برای این اتصال فعال نیست؛ مالک باید آن را در پنل Hub اعطا کند."
                if exc.status_code == 429:
                    return "سهمیهٔ درخواست‌های ارائه‌دهنده موقتاً پر شده است؛ بعداً دوباره تلاش کن."
                if exc.status_code == 503:
                    return "ارائه‌دهندهٔ انتخاب‌شده در Hub در دسترس یا پیکربندی نشده است."
                if exc.status_code == 502:
                    return "مدل نتوانست یک طرح معتبر تولید کند؛ هدف را دقیق‌تر بنویس و دوباره تلاش کن."
                if exc.status_code in {404, 405}:
                    return "نسخهٔ فعلی Hub از طرح پایدار و پیوند شواهد پشتیبانی نمی‌کند؛ ابتدا ارتقای سازگار Hub لازم است."
                raise
            steps = result.get("steps")
            if (
                result.get("provider_mode") != provider_mode
                or result.get("execution_started") is not False
                or type(result.get("tasks_created")) is not int
                or result.get("tasks_created") != 0
                or not isinstance(steps, list)
            ):
                return "پاسخ Hub با قرارداد طرح امن سازگار نبود؛ هیچ طرحی ذخیره نشد."
            hub_plan_id = result.get("hub_plan_id")
            hub_plan_digest = result.get("hub_plan_digest")
            plan_contract = result.get("plan_contract")
            if callable(persisted_plan_creator) and (
                result.get("contract_version") != "telegram_persisted_agent_plan.v1"
                or not isinstance(hub_plan_id, str)
                or not isinstance(hub_plan_digest, str)
                or not isinstance(plan_contract, dict)
                or plan_contract.get("contract_version") != "telegram_agent_plan.v1"
            ):
                return "شناسه، Digest یا قرارداد پایدار HUB معتبر نبود؛ هیچ طرح محلی ذخیره نشد."
            contract_note = ""
            if plan_contract is not None:
                if (
                    not isinstance(plan_contract, dict)
                    or not isinstance(plan_contract.get("steps"), list)
                    or len(plan_contract["steps"]) != len(steps)
                ):
                    return "قرارداد نسخه‌دار Hub با فهرست مراحل قدیمی سازگار نیست؛ هیچ طرحی ذخیره نشد."
                for legacy_step, contract_step in zip(steps, plan_contract["steps"]):
                    if (
                        not isinstance(legacy_step, dict)
                        or not isinstance(legacy_step.get("description"), str)
                        or not isinstance(contract_step, dict)
                        or not isinstance(contract_step.get("description"), str)
                        or legacy_step["description"] != contract_step["description"][:400]
                    ):
                        return "مراحل قرارداد Hub با پاسخ سازگاری مطابقت ندارند؛ هیچ طرحی ذخیره نشد."
                try:
                    plan = task_plans.create_from_contract(
                        telegram_user_id,
                        task_type,
                        plan_contract,
                        hub_plan_id=hub_plan_id if callable(persisted_plan_creator) else None,
                        hub_plan_digest=hub_plan_digest if callable(persisted_plan_creator) else None,
                    )
                except (TaskPlanError, ValueError):
                    return "قرارداد معیارهای پذیرش یا گراف مراحل نامعتبر است؛ هیچ طرحی ذخیره نشد."
                criteria_preview = "\n".join(
                    f"- {item.criterion_id}: {item.statement}"
                    for item in plan.acceptance_criteria
                )
                verification_preview = "\n".join(
                    f"- {item}" for item in plan.verification_steps
                )
                missing_preview = "\n".join(
                    f"- {item}" for item in plan_contract["missing_information"]
                )
                clarification_preview = "\n".join(
                    f"- {item}" for item in plan_contract["clarification_questions"]
                )
                research_preview = "\n".join(
                    f"- {item}" for item in plan_contract["research_questions"]
                )
                contract_note = (
                    f"\nقرارداد: {plan.contract_version} · وضعیت برنامه‌ریزی: {plan.planning_status}"
                    f"\nمعیارهای پذیرش (هنوز ارزیابی نشده‌اند):\n{criteria_preview}"
                    f"\nروش‌های راستی‌آزمایی پیشنهادی:\n{verification_preview}"
                    f"\nتوجه: وجود معیار و روش بررسی به‌معنای موفقیت آن نیست."
                )
                if plan.planning_status == "needs_clarification":
                    contract_note += (
                        f"\nاطلاعات ناقص:\n{missing_preview}"
                        f"\nپرسش‌های لازم برای شفاف‌سازی:\n{clarification_preview}"
                    )
                    run_instruction = (
                        "\nاین طرح تا زمان رفع ابهام و ساخت پیش‌نمایش جدید قابل اجرا نیست."
                    )
                elif plan.planning_status == "needs_research":
                    contract_note += f"\nپرسش‌های پژوهشی لازم:\n{research_preview}"
                    run_instruction = (
                        "\nاین طرح تا زمان تکمیل پژوهش و ساخت پیش‌نمایش جدید قابل اجرا نیست."
                    )
                else:
                    run_instruction = (
                        f"\nبرای بررسی و شروع صریح مراحل: /taskplanrun {plan.plan_id}"
                    )
            else:
                # Backward compatibility with older Hub instances that expose only descriptions.
                descriptions: list[str] = []
                dependencies: list[list[int]] | None = None
                has_dependency_metadata = any(
                    isinstance(item, dict) and "depends_on" in item for item in steps
                )
                parsed_dependencies: list[list[int]] = []
                for index, item in enumerate(steps):
                    if not isinstance(item, dict) or not isinstance(item.get("description"), str):
                        return "پاسخ مدل شامل مراحل نامعتبر بود؛ هیچ طرحی ذخیره نشد."
                    descriptions.append(item["description"])
                    if has_dependency_metadata:
                        raw_dependencies = item.get("depends_on", [] if index == 0 else [index])
                        if not isinstance(raw_dependencies, list):
                            return "گراف وابستگی مدل نامعتبر بود؛ هیچ طرحی ذخیره نشد."
                        converted: list[int] = []
                        for dependency in raw_dependencies:
                            if isinstance(dependency, bool) or not isinstance(dependency, int):
                                return "شماره پیش‌نیاز مدل نامعتبر بود؛ هیچ طرحی ذخیره نشد."
                            converted.append(dependency - 1)
                        parsed_dependencies.append(converted)
                if has_dependency_metadata:
                    dependencies = parsed_dependencies
                try:
                    plan = task_plans.create(
                        telegram_user_id, task_type, descriptions, dependencies=dependencies
                    )
                except (TaskPlanError, ValueError):
                    return "طرح تولیدشده یا گراف وابستگی آن معتبر نیست؛ هیچ طرحی ذخیره نشد."
                run_instruction = f"\nبرای ثبت صریح مراحل: /taskplanrun {plan.plan_id}"
            preview = "\n".join(
                f"{index + 1}. {step.description}"
                + (
                    " · معیارهای مرتبط: " + ", ".join(step.verifies_criteria)
                    if step.verifies_criteria else ""
                )
                + (f" · راستی‌آزمایی: {step.verification}" if step.verification else "")
                for index, step in enumerate(plan.steps)
            )
            provider = _safe_progress_value(result.get("provider"), limit=40) or "unknown"
            remote_note = (
                "\nحالت remote استفاده شد؛ ممکن است هزینهٔ ارائه‌دهنده اعمال شود."
                if provider_mode == "remote"
                else ""
            )
            return (
                "پیش‌نمایش هوشمند ذخیره شد؛ هیچ وظیفه‌ای ایجاد یا اجرا نشده است."
                f"\nProvider: {provider}"
                f"\nشناسه طرح: {plan.plan_id}"
                f"\nنوع: {plan.task_type}\n{preview}"
                f"{contract_note}"
                f"{run_instruction}"
                f"{remote_note}"
            )
        if command == "/taskplan":
            if task_plans is None:
                return "ذخیره‌سازی طرح وظایف در دسترس نیست."
            if "|" not in argument:
                return "روش استفاده: /taskplan task.type | مرحله اول ; مرحله دوم"
            task_type, raw_steps = (part.strip() for part in argument.split("|", 1))
            try:
                descriptions, dependencies = _parse_task_plan_spec(raw_steps)
                plan = task_plans.create(
                    telegram_user_id,
                    task_type,
                    descriptions,
                    dependencies=dependencies,
                )
            except (TaskPlanError, ValueError):
                return (
                    "طرح معتبر نیست؛ ۲ تا ۸ مرحله غیرخالی لازم است. برای وابستگی صریح از "
                    "«1: آماده‌سازی ; 2: بررسی <- 1 ; 3: انتشار <- 1,2» استفاده کن."
                )
            preview = "\n".join(
                f"{index + 1}. {step.description}"
                + (
                    " · پیش‌نیاز: " + ",".join(str(item + 1) for item in step.depends_on)
                    if step.depends_on else " · بدون پیش‌نیاز"
                )
                for index, step in enumerate(plan.steps)
            )
            return (
                "پیش‌نمایش گراف وظایف ذخیره شد؛ هنوز هیچ وظیفه‌ای به Hub ارسال نشده است.\n"
                f"شناسه طرح: {plan.plan_id}\n"
                f"نوع: {plan.task_type}\n{preview}\n"
                f"برای شروع صریح اجرا: /taskplanrun {plan.plan_id}\n"
                "فقط مراحل ریشه ابتدا ارسال می‌شوند؛ مراحل وابسته پس از موفقیت همه پیش‌نیازها به‌طور خودکار ثبت می‌شوند."
            )
        if command == "/taskplanpause":
            if task_plans is None:
                return "ذخیره‌سازی طرح وظایف در دسترس نیست."
            if not argument:
                return "روش استفاده: /taskplanpause PLAN_ID"
            try:
                plan_id = str(UUID(argument))
                plan = task_plans.get_for_user(plan_id, telegram_user_id)
            except (TaskPlanError, ValueError):
                return "شناسه طرح نامعتبر است."
            if plan is None:
                return "طرح پیدا نشد، منقضی شده یا متعلق به این اتصال ربات نیست."
            if plan.contract_version and plan.planning_status != "ready_for_review":
                return (
                    "این طرح هنوز آمادهٔ اجرا نیست. ابتدا ابهام‌ها یا پژوهش‌های لازم را "
                    "برطرف کن و یک پیش‌نمایش جدید بساز."
                )
            if plan.submitted_count == 0:
                return "این طرح هنوز شروع نشده است؛ ابتدا /taskplanrun را اجرا کن."
            try:
                changed = task_plans.set_paused(plan_id, telegram_user_id, True)
            except (TaskPlanError, ValueError):
                return "مکث طرح ذخیره نشد؛ وضعیت فایل خصوصی طرح را بررسی کن."
            if not changed:
                return "این طرح از قبل در حالت مکث است."
            return (
                "طرح در حالت مکث قرار گرفت. وظایفی که قبلاً به Hub ارسال شده‌اند ادامه دارند؛ "
                "فقط ثبت خودکار مراحل وابسته متوقف شد.\n"
                f"برای ادامهٔ صریح: /taskplanresume {plan_id} CONFIRM"
            )
        if command == "/taskplanresume":
            parts = argument.split()
            if len(parts) != 2 or parts[1].upper() != "CONFIRM":
                return "برای ادامهٔ طرح، تأیید صریح لازم است: /taskplanresume PLAN_ID CONFIRM"
            if task_plans is None:
                return "ذخیره‌سازی طرح وظایف در دسترس نیست."
            try:
                plan_id = str(UUID(parts[0]))
                plan = task_plans.get_for_user(plan_id, telegram_user_id)
            except (TaskPlanError, ValueError):
                return "شناسه طرح نامعتبر است."
            if plan is None:
                return "طرح پیدا نشد، منقضی شده یا متعلق به این اتصال ربات نیست."
            if not plan.paused:
                return "این طرح در حالت مکث نیست."
            try:
                changed = task_plans.set_paused(plan_id, telegram_user_id, False)
            except (TaskPlanError, ValueError):
                return "ادامهٔ طرح ذخیره نشد؛ وضعیت فایل خصوصی طرح را بررسی کن."
            if not changed:
                return "مکث طرح از قبل برداشته شده است."
            return (
                "مکث طرح برداشته شد. در نوبت بعدی پایش، فقط مراحلی که همهٔ پیش‌نیازهایشان "
                "با موفقیت تکمیل شده‌اند به Hub ارسال می‌شوند."
            )
        if command == "/taskplans":
            if task_plans is None:
                return "ذخیره‌سازی طرح وظایف در دسترس نیست."
            try:
                plans = task_plans.list_for_user(telegram_user_id)
            except (TaskPlanError, ValueError):
                return "فهرست طرح‌های ذخیره‌شده در دسترس نیست."
            return _format_result({
                "count": len(plans),
                "plans": [
                    {
                        "plan_id": plan.plan_id,
                        "task_type": plan.task_type,
                        "paused": plan.paused,
                        "submitted_steps": plan.submitted_count,
                        "blocked_steps": sum(bool(step.blocked_reason) for step in plan.steps),
                        "ready_root_steps": sum(
                            step.task_id is None and not step.blocked_reason and not step.depends_on
                            for step in plan.steps
                        ),
                        "total_steps": len(plan.steps),
                        "created_at": plan.created_at,
                    }
                    for plan in plans
                ],
            })
        if command == "/taskplanstatus":
            if task_plans is None:
                return "ذخیره‌سازی طرح وظایف در دسترس نیست."
            if not argument:
                return "روش استفاده: /taskplanstatus PLAN_ID"
            try:
                plan_id = str(UUID(argument))
                plan = task_plans.get_for_user(plan_id, telegram_user_id)
            except (TaskPlanError, ValueError):
                return "شناسه طرح نامعتبر است."
            if plan is None:
                return "طرح پیدا نشد، منقضی شده یا متعلق به این اتصال ربات نیست."
            lines = [
                "وضعیت مراحل طرح",
                f"شناسه طرح: {plan.plan_id}",
                f"ارسال‌شده به Hub: {plan.submitted_count} از {len(plan.steps)}",
                "وضعیت طرح: " + ("مکث‌شده" if plan.paused else ("شروع‌نشده" if plan.submitted_count == 0 else "فعال")),
            ]
            for index, step in enumerate(plan.steps):
                dependencies_label = (
                    " · پیش‌نیاز: " + ",".join(str(item + 1) for item in step.depends_on)
                    if step.depends_on else ""
                )
                if step.blocked_reason:
                    blocked_by = (
                        " · وابستگی ناموفق: " + ",".join(str(item + 1) for item in step.blocked_by)
                        if step.blocked_by else ""
                    )
                    lines.append(f"{index + 1}. مسدود ({step.blocked_reason}){blocked_by}{dependencies_label}")
                    continue
                if step.task_id is None:
                    label = "آماده ارسال" if not step.depends_on else "در انتظار موفقیت پیش‌نیازها"
                    lines.append(f"{index + 1}. {label}{dependencies_label}")
                    continue
                try:
                    task = await hub.get_task(telegram_user_id, step.task_id)
                except HubClientError:
                    lines.append(f"{index + 1}. وضعیت در دسترس نیست — {step.task_id}")
                    continue
                status = task.get("status") if isinstance(task, dict) else None
                status_label = (
                    _task_status_label(status)
                    if isinstance(status, str) and status in TASK_STATUSES
                    else "نامشخص"
                )
                lines.append(f"{index + 1}. {status_label} — {step.task_id}{dependencies_label}")
            return "\n".join(lines)
        if command in {"/taskplanaccept", "/taskplanreject"}:
            parts = argument.split(maxsplit=2)
            if len(parts) != 3:
                return (
                    "روش استفاده: "
                    f"{command} PLAN_ID ac_001 توضیح کوتاهِ بررسی مالک"
                )
            if task_plans is None:
                return "ذخیره‌سازی طرح وظایف در دسترس نیست."
            if hub is None:
                return "اتصال Hub برای بررسی شواهد اجرای معیار در دسترس نیست."
            try:
                plan_id = str(UUID(parts[0]))
                plan = task_plans.get_for_user(plan_id, telegram_user_id)
            except (TaskPlanError, ValueError):
                return "شناسه طرح نامعتبر است."
            if plan is None:
                return "طرح پیدا نشد، منقضی شده یا متعلق به این اتصال ربات نیست."
            criterion_id = parts[1]
            if not any(item.criterion_id == criterion_id for item in plan.acceptance_criteria):
                return "شناسه معیار در این طرح وجود ندارد."
            decision = "accepted" if command == "/taskplanaccept" else "rejected"
            try:
                report = await evaluate_task_plan_evidence(hub, telegram_user_id, plan)
                criterion_report = next(
                    item for item in report.acceptance_criteria
                    if item.criterion_id == criterion_id
                )
                evidence_status = criterion_report.evidence_status
                if decision == "accepted" and evidence_status != "execution_evidence_available":
                    return (
                        "پذیرش ممکن نیست: شواهد اجرای معتبر برای همه مراحل مرتبط با این معیار "
                        "در دسترس نیست. ابتدا /taskplanevaluate را بررسی کن."
                    )
                if decision == "rejected" and evidence_status not in {
                    "execution_evidence_available", "needs_attention", "insufficient_evidence"
                }:
                    return (
                        "رد معیار در این وضعیت ممکن نیست؛ ابتدا وضعیت اجرا و شواهد را "
                        "با /taskplanevaluate بررسی کن."
                    )
                changed = task_plans.review_criterion(
                    plan_id, telegram_user_id, criterion_id, decision, parts[2]
                )
            except (TaskPlanError, ValueError):
                return "بازبینی مالک ذخیره نشد؛ متن دلیل باید ۵ تا ۲۴۰ نویسه باشد."
            if not changed:
                return "همین تصمیم مالک با همین توضیح قبلاً ثبت شده است."
            label = "پذیرفته شد" if decision == "accepted" else "رد شد"
            return (
                f"تصمیم مالک برای {criterion_id} ثبت شد: {label}.\n"
                "این یک تأیید انسانیِ ثبت‌شده است، نه ارزیابی خودکار یا اثبات معنایی موفقیت هدف. "
                "فیلد goal_satisfaction همچنان not_evaluated باقی می‌ماند."
            )
        if command == "/taskplanevaluate":
            if task_plans is None:
                return "ذخیره‌سازی طرح وظایف در دسترس نیست."
            if not argument:
                return "روش استفاده: /taskplanevaluate PLAN_ID"
            if hub is None:
                return "اتصال Hub برای خواندن شواهد نتایج در دسترس نیست."
            try:
                plan_id = str(UUID(argument))
                plan = task_plans.get_for_user(plan_id, telegram_user_id)
            except (TaskPlanError, ValueError):
                return "شناسه طرح نامعتبر است."
            if plan is None:
                return "طرح پیدا نشد، منقضی شده یا متعلق به این اتصال ربات نیست."
            report = await evaluate_task_plan_evidence(hub, telegram_user_id, plan)
            return _format_result(report.as_dict())
        if command == "/taskplanwatch":
            if task_plans is None or task_watches is None:
                return "ذخیره‌سازی طرح یا پایش وظایف در دسترس نیست."
            if not argument:
                return "روش استفاده: /taskplanwatch PLAN_ID"
            try:
                plan_id = str(UUID(argument))
                plan = task_plans.get_for_user(plan_id, telegram_user_id)
            except (TaskPlanError, ValueError):
                return "شناسه طرح نامعتبر است."
            if plan is None:
                return "طرح پیدا نشد، منقضی شده یا متعلق به این اتصال ربات نیست."
            submitted = [
                (index, step.task_id)
                for index, step in enumerate(plan.steps)
                if step.task_id is not None
            ]
            if not submitted:
                return "هنوز هیچ مرحله‌ای به Hub ارسال نشده است؛ ابتدا /taskplanrun را اجرا کن."

            semaphore = asyncio.Semaphore(4)

            async def read_plan_step(index: int, task_id: str):
                async with semaphore:
                    try:
                        task = await hub.get_task(telegram_user_id, task_id)
                    except HubClientError as exc:
                        return index, task_id, None, exc.status_code if exc.status_code is not None else 0
                status = task.get("status") if isinstance(task, dict) else None
                if not isinstance(status, str) or status not in TASK_STATUSES:
                    return index, task_id, None, 0
                return index, task_id, status, None

            results = await asyncio.gather(
                *(read_plan_step(index, task_id) for index, task_id in submitted)
            )
            active_entries = [
                (task_id, status)
                for _index, task_id, status, error in results
                if error is None and isinstance(status, str) and status not in TERMINAL_TASK_STATUSES
            ]
            terminal_count = sum(
                error is None and isinstance(status, str) and status in TERMINAL_TASK_STATUSES
                for _index, _task_id, status, error in results
            )
            unavailable_count = sum(error is not None for _index, _task_id, _status, error in results)
            if not active_entries:
                return (
                    "هیچ مرحله فعال و قابل‌پایشی پیدا نشد.\n"
                    f"مراحل نهایی: {terminal_count} · در دسترس نبود: {unavailable_count}"
                )
            try:
                added_ids = task_watches.add_many(active_entries, telegram_user_id)
            except (TaskWatchError, ValueError):
                return "ظرفیت پایش کافی نیست یا ذخیره‌سازی نامعتبر است؛ هیچ پایشی از این طرح ثبت نشد."
            already_watched = len(active_entries) - len(added_ids)
            return (
                "پایش گروهی طرح بررسی و ثبت شد.\n"
                f"شناسه طرح: {plan.plan_id}\n"
                f"پایش جدید: {len(added_ids)} · از قبل فعال: {already_watched}\n"
                f"مراحل نهایی: {terminal_count} · در دسترس نبود: {unavailable_count}\n"
                "اعلان هر مرحله پس از تغییر وضعیت جداگانه ارسال می‌شود."
            )
        if command == "/taskplancancel":
            parts = argument.split()
            if len(parts) != 2 or parts[1].upper() != "CONFIRM":
                return "برای لغو گروهی، دستور دقیق را با تأیید صریح بفرست: /taskplancancel PLAN_ID CONFIRM"
            if task_plans is None:
                return "ذخیره‌سازی طرح وظایف در دسترس نیست."
            try:
                plan_id = str(UUID(parts[0]))
                plan = task_plans.get_for_user(plan_id, telegram_user_id)
            except (TaskPlanError, ValueError):
                return "شناسه طرح نامعتبر است."
            if plan is None:
                return "طرح پیدا نشد، منقضی شده یا متعلق به این اتصال ربات نیست."
            submitted = [
                (index, step.task_id)
                for index, step in enumerate(plan.steps)
                if step.task_id is not None
            ]
            if not submitted:
                return "این طرح هنوز هیچ وظیفه‌ای در Hub ندارد."
            semaphore = asyncio.Semaphore(4)

            async def cancel_plan_step(index: int, task_id: str):
                async with semaphore:
                    try:
                        result = await hub.cancel_task(telegram_user_id, task_id)
                    except HubClientError as exc:
                        if exc.status_code == 409:
                            return index, task_id, "not_cancellable"
                        if exc.status_code == 404:
                            return index, task_id, "not_found"
                        return index, task_id, "unknown"
                status = result.get("status") if isinstance(result, dict) else None
                if status == "cancelled":
                    return index, task_id, "cancelled"
                if isinstance(status, str) and status in TASK_STATUSES:
                    return index, task_id, status
                return index, task_id, "unknown"

            results = await asyncio.gather(
                *(cancel_plan_step(index, task_id) for index, task_id in submitted)
            )
            lines = [
                "درخواست لغو گروهی طرح بررسی شد؛ وظایف درحال‌اجرا یا نهایی به‌زور متوقف نمی‌شوند.",
                f"شناسه طرح: {plan.plan_id}",
            ]
            cancelled_count = 0
            for index, task_id, outcome in results:
                if outcome == "cancelled":
                    label = "لغو شد"
                    cancelled_count += 1
                elif outcome == "not_cancellable":
                    label = "درحال‌اجرا یا نهایی؛ لغو نشد"
                elif outcome == "not_found":
                    label = "پیدا نشد یا متعلق به این اتصال نیست"
                elif outcome == "unknown":
                    label = "نتیجه نامشخص؛ وضعیت را دوباره بررسی کن"
                else:
                    label = "وضعیت: " + _task_status_label(outcome)
                lines.append(f"{index + 1}. {label} — {task_id}")
            lines.append(f"لغوشده: {cancelled_count} از {len(submitted)} مرحله")
            lines.append(f"وضعیت نهایی هر مرحله: /taskplanstatus {plan.plan_id}")
            return "\n".join(lines)
        if command == "/taskplanrun":
            if task_plans is None:
                return "ذخیره‌سازی طرح وظایف در دسترس نیست."
            if not argument:
                return "روش استفاده: /taskplanrun PLAN_ID"
            try:
                plan_id = str(UUID(argument))
                plan = task_plans.get_for_user(plan_id, telegram_user_id)
            except (TaskPlanError, ValueError):
                return "شناسه طرح نامعتبر است."
            if plan is None:
                return "طرح پیدا نشد، منقضی شده یا متعلق به این اتصال ربات نیست."
            if plan.contract_version and plan.planning_status != "ready_for_review":
                return (
                    "این طرح هنوز آمادهٔ اجرا نیست. ابتدا ابهام‌ها یا پژوهش‌های لازم را "
                    "برطرف کن و یک پیش‌نمایش جدید بساز."
                )
            if plan.paused:
                return f"این طرح در حالت مکث است؛ برای ادامهٔ صریح /taskplanresume {plan.plan_id} CONFIRM را بفرست."
            submitted_ids = [step.task_id for step in plan.steps]
            root_indices = [
                index for index, step in enumerate(plan.steps)
                if not step.depends_on and not step.blocked_reason
            ]
            if not root_indices:
                return "این طرح مرحله ریشهٔ قابل‌ارسال ندارد؛ وضعیت طرح را بررسی کن."
            for index in root_indices:
                step = plan.steps[index]
                if step.task_id is not None:
                    binding_state = await ensure_task_plan_binding(
                        hub, task_plans, telegram_user_id, plan, index
                    )
                    if binding_state not in {"bound", "not_required"}:
                        return (
                            f"مرحله {index + 1} در Hub ثبت شده، اما پیوند آن با طرح پایدار تأیید نشده است.\n"
                            "همان دستور /taskplanrun را دوباره بفرست تا پیوند امن تطبیق داده شود."
                        )
                    continue
                idempotency_key = f"telegram-plan-{plan.plan_id}-{index + 1}"
                try:
                    result = await hub.create_task(
                        telegram_user_id,
                        plan.task_type,
                        step.description,
                        idempotency_key=idempotency_key,
                    )
                except HubClientError:
                    submitted_count = sum(task_id is not None for task_id in submitted_ids)
                    return (
                        f"ثبت طرح در مرحله {index + 1} متوقف شد؛ "
                        f"{submitted_count} از {len(plan.steps)} مرحله ثبت محلی شده است.\n"
                        "پس از رفع خطا، همان دستور /taskplanrun را دوباره بفرست؛ "
                        "کلیدهای idempotency از ثبت تکراری جلوگیری می‌کنند."
                    )
                raw_task_id = result.get("task_id") if isinstance(result, dict) else None
                try:
                    task_id = str(UUID(str(raw_task_id)))
                except (ValueError, TypeError, AttributeError):
                    return (
                        f"پاسخ Hub برای مرحله {index + 1} شناسه معتبر نداشت. "
                        "همان دستور را دوباره بفرست تا نتیجه با همان کلید idempotency بازیابی شود."
                    )
                try:
                    task_plans.mark_submitted(
                        plan.plan_id, telegram_user_id, index, task_id
                    )
                except (TaskPlanError, ValueError):
                    return (
                        f"مرحله {index + 1} در Hub ثبت شد، اما checkpoint محلی ذخیره نشد. "
                        "همان دستور را دوباره بفرست؛ ثبت تکراری انجام نخواهد شد."
                    )
                submitted_ids[index] = task_id
                binding_state = await ensure_task_plan_binding(
                    hub, task_plans, telegram_user_id, plan, index, task_id
                )
                if binding_state not in {"bound", "not_required"}:
                    return (
                        f"مرحله {index + 1} در Hub ثبت شد، اما پیوند آن با طرح پایدار تأیید نشد.\n"
                        "همان دستور /taskplanrun را دوباره بفرست؛ کلید idempotency از ثبت تکراری جلوگیری می‌کند."
                    )
            root_submitted = [
                (index, submitted_ids[index])
                for index in root_indices
                if submitted_ids[index] is not None
            ]
            if task_watches is not None and root_submitted:
                try:
                    task_watches.add_many(
                        [(task_id, "queued") for _index, task_id in root_submitted],
                        telegram_user_id,
                    )
                except (TaskWatchError, ValueError):
                    LOGGER.warning("Root task watches could not be registered for plan %s", plan.plan_id)
            lines = [
                "مراحل ریشهٔ طرح به Hub ارسال شدند؛ مراحل وابسته خودکار و فقط پس از موفقیت پیش‌نیازها ثبت می‌شوند.",
                f"شناسه طرح: {plan.plan_id}",
            ]
            lines.extend(
                f"{index + 1}. {task_id}"
                for index, task_id in root_submitted
            )
            lines.append("برای مشاهدهٔ گراف و وضعیت همه مراحل: /taskplanstatus " + plan.plan_id)
            if task_watches is not None:
                lines.append("برای دریافت اعلان تغییر وضعیت: /taskplanwatch " + plan.plan_id)
            return "\n".join(lines)
        if command == "/taskstatus":
            if not argument:
                return "روش استفاده: /taskstatus TASK_ID"
            try:
                task_id = str(UUID(argument))
            except ValueError:
                return "شناسه وظیفه باید یک UUID معتبر باشد."
            return _format_result(await hub.get_task(telegram_user_id, task_id))
        if command == "/taskprogress":
            if not argument:
                return "روش استفاده: /taskprogress TASK_ID"
            try:
                task_id = str(UUID(argument))
            except ValueError:
                return "شناسه وظیفه باید یک UUID معتبر باشد."
            try:
                task = await hub.get_task(telegram_user_id, task_id)
            except HubClientError as exc:
                if exc.status_code == 404:
                    return "وظیفه پیدا نشد یا متعلق به این اتصال ربات نیست."
                raise
            try:
                history = await hub.get_task_history(
                    telegram_user_id, task_id, limit=10
                )
            except HubClientError as exc:
                if exc.status_code == 404:
                    return "وظیفه پیدا نشد یا متعلق به این اتصال ربات نیست."
                history = None
            return _format_task_progress(task, history, task_id)
        if command == "/taskhistory":
            if not argument:
                return "روش استفاده: /taskhistory TASK_ID [CURSOR]"
            parts = argument.split(maxsplit=1)
            try:
                task_id = str(UUID(parts[0]))
            except ValueError:
                return "شناسه وظیفه باید یک UUID معتبر باشد."
            cursor = parts[1] if len(parts) > 1 else None
            try:
                result = await hub.get_task_history(
                    telegram_user_id, task_id, limit=20, cursor=cursor
                )
            except ValueError:
                return "نشانگر صفحه تاریخچه نامعتبر است."
            except HubClientError as exc:
                if exc.status_code == 404:
                    return "وظیفه پیدا نشد یا متعلق به این اتصال ربات نیست."
                raise
            next_cursor = result.get("next_cursor")
            visible = {key: value for key, value in result.items() if key != "next_cursor"}
            rendered = _format_result(visible)
            if result.get("has_more") and isinstance(next_cursor, str) and next_cursor:
                return rendered + f"\n\nصفحه بعد: /taskhistory {task_id} {next_cursor}"
            return rendered
        if command == "/taskwatch":
            if not argument:
                return "روش استفاده: /taskwatch TASK_ID"
            if task_watches is None:
                return "ذخیره‌سازی پایش وظایف در دسترس نیست."
            try:
                task_id = str(UUID(argument))
            except ValueError:
                return "شناسه وظیفه باید یک UUID معتبر باشد."
            try:
                task = await hub.get_task(telegram_user_id, task_id)
            except HubClientError as exc:
                if exc.status_code == 404:
                    return "وظیفه پیدا نشد یا متعلق به این اتصال ربات نیست."
                raise
            current_status = task.get("status")
            if not isinstance(current_status, str) or current_status not in TASK_STATUSES:
                return "Hub وضعیت معتبری برای این وظیفه برنگرداند."
            if current_status in TERMINAL_TASK_STATUSES:
                return "این وظیفه قبلاً به وضعیت نهایی رسیده است؛ پایشی ثبت نشد."
            try:
                added = task_watches.add(task_id, telegram_user_id, current_status)
            except (TaskWatchError, ValueError):
                return "ثبت پایش انجام نشد؛ ظرفیت ذخیره‌سازی را بررسی کن."
            if not added:
                return "پایش این وظیفه از قبل فعال است."
            return (
                "پایش وضعیت وظیفه فعال شد. هنگام تغییر وضعیت، پیام جداگانه دریافت می‌کنی.\n"
                f"شناسه: {task_id}\nوضعیت فعلی: {_task_status_label(current_status)}"
            )
        if command == "/taskunwatch":
            if not argument:
                return "روش استفاده: /taskunwatch TASK_ID"
            if task_watches is None:
                return "ذخیره‌سازی پایش وظایف در دسترس نیست."
            try:
                task_id = str(UUID(argument))
            except ValueError:
                return "شناسه وظیفه باید یک UUID معتبر باشد."
            try:
                removed = task_watches.remove(task_id, telegram_user_id)
            except (TaskWatchError, ValueError):
                return "توقف پایش انجام نشد؛ وضعیت ذخیره‌سازی را بررسی کن."
            return "پایش وظیفه متوقف شد." if removed else "برای این وظیفه پایش فعالی ثبت نشده است."
        if command == "/taskwatches":
            if task_watches is None:
                return "ذخیره‌سازی پایش وظایف در دسترس نیست."
            try:
                watches = task_watches.list_for_user(telegram_user_id)
            except TaskWatchError:
                return "فهرست پایش‌ها در دسترس نیست."
            return _format_result({
                "count": len(watches),
                "watches": [
                    {"task_id": item.task_id, "status": item.last_status}
                    for item in watches
                ],
            })
        if command == "/taskresult":
            if not argument:
                return "روش استفاده: /taskresult TASK_ID"
            try:
                task_id = str(UUID(argument))
            except ValueError:
                return "شناسه وظیفه باید یک UUID معتبر باشد."
            try:
                return _format_result(await hub.get_task_result(telegram_user_id, task_id))
            except HubClientError as exc:
                if exc.status_code == 409:
                    return "نتیجه هنوز آماده نیست؛ ابتدا وضعیت را با /taskstatus بررسی کن."
                if exc.status_code == 413:
                    return "نتیجه از حد مجاز نمایش در تلگرام بزرگ‌تر است."
                raise
        if command == "/taskcancel":
            if not argument:
                return "روش استفاده: /taskcancel TASK_ID"
            try:
                task_id = str(UUID(argument))
            except ValueError:
                return "شناسه وظیفه باید یک UUID معتبر باشد."
            try:
                return _format_result(await hub.cancel_task(telegram_user_id, task_id))
            except HubClientError as exc:
                if exc.status_code == 409:
                    return "فقط وظایف در صف یا منتظر تأیید قابل لغو هستند؛ وظیفه اجراشده یا نهایی لغو نمی‌شود."
                if exc.status_code == 404:
                    return "وظیفه پیدا نشد یا متعلق به این اتصال ربات نیست."
                raise
        if command == "/videoproviders":
            return _format_result(await hub.list_video_providers(telegram_user_id))
        if command == "/videoroute":
            arguments = argument.split()
            usage = (
                "روش استفاده: /videoroute SECONDS ASPECT [720p|1080p] "
                "[remote-ok spend-ok USD_CAP] — فقط پیش‌نمایش؛ تولید شروع نمی‌شود."
            )
            if len(arguments) not in {2, 3, 6}:
                return usage
            if not arguments[0].isascii() or not arguments[0].isdigit():
                return usage
            duration = int(arguments[0])
            aspect_ratio = arguments[1]
            resolution = arguments[2] if len(arguments) >= 3 else "720p"
            remote_processing_approved = False
            remote_spend_approved = False
            max_remote_cost_usd = 0.0
            if len(arguments) == 6:
                if arguments[3:5] != ["remote-ok", "spend-ok"]:
                    return usage
                try:
                    max_remote_cost_usd = float(arguments[5])
                except ValueError:
                    return "سقف هزینه باید یک عدد معتبر بر حسب دلار باشد."
                if (
                    not math.isfinite(max_remote_cost_usd)
                    or not 0 <= max_remote_cost_usd <= 10_000
                ):
                    return "سقف هزینه باید بین صفر تا ۱۰۰۰۰ دلار باشد."
                remote_processing_approved = True
                remote_spend_approved = True
            try:
                result = await hub.preview_video_route(
                    telegram_user_id,
                    duration_seconds=duration,
                    aspect_ratio=aspect_ratio,
                    resolution=resolution,
                    remote_processing_approved=remote_processing_approved,
                    remote_spend_approved=remote_spend_approved,
                    max_remote_cost_usd=max_remote_cost_usd,
                )
            except ValueError:
                return usage
            return _format_result(result)
        if command == "/videohistory":
            try:
                result = await hub.list_video_generations(
                    telegram_user_id, cursor=argument or None, limit=10
                )
            except ValueError:
                return "نشانگر صفحه تاریخچه ویدئو نامعتبر است؛ /videohistory را بدون شناسه اجرا کن."
            next_cursor = result.get("next_cursor")
            visible = {key: value for key, value in result.items() if key != "next_cursor"}
            rendered = _format_result(visible)
            if result.get("has_more") and isinstance(next_cursor, str) and next_cursor:
                return rendered + f"\n\nصفحه بعد: /videohistory {next_cursor}"
            return rendered
        if command == "/videostatus":
            if not argument:
                return "روش استفاده: /videostatus GENERATION_ID"
            try:
                generation_id = str(UUID(argument))
            except ValueError:
                return "شناسه تولید ویدئو باید یک UUID معتبر باشد."
            try:
                return _format_result(
                    await hub.get_video_generation(telegram_user_id, generation_id)
                )
            except HubClientError as exc:
                if exc.status_code == 404:
                    return "تولید ویدئو پیدا نشد یا متعلق به حساب متصل نیست."
                raise
        if command == "/videocancel":
            if not argument:
                return "روش استفاده: /videocancel GENERATION_ID"
            try:
                generation_id = str(UUID(argument))
            except ValueError:
                return "شناسه تولید ویدئو باید یک UUID معتبر باشد."
            try:
                return _format_result(
                    await hub.cancel_video_generation(telegram_user_id, generation_id)
                )
            except HubClientError as exc:
                if exc.status_code == 409:
                    return "فقط تولیدهای آماده یا در صف، پیش از ارسال به ارائه‌دهنده، قابل لغو هستند."
                if exc.status_code == 404:
                    return "تولید ویدئو پیدا نشد یا متعلق به حساب متصل نیست."
                raise
        if command == "/videodrafts":
            if not argument:
                return "روش استفاده: /videodrafts ANALYSIS_ID"
            try:
                analysis_id = str(UUID(argument))
            except ValueError:
                return "شناسه تحلیل ویدئو باید یک UUID معتبر باشد."
            try:
                result = await hub.list_video_render_drafts(telegram_user_id, analysis_id)
            except HubClientError as exc:
                if exc.status_code == 404:
                    return "تحلیل ویدئو پیدا نشد یا متعلق به حساب متصل نیست."
                if exc.status_code == 409:
                    return "تحلیل باید ابتدا با موفقیت تکمیل شود."
                raise
            return _format_result({
                **result,
                "render_kind": "deterministic_ffmpeg",
                "note": "فقط Draftهای آماده‌شده قابل رندر هستند؛ آماده‌سازی Timeline در داشبورد Hub انجام می‌شود.",
            })

        if command == "/videorenders":
            try:
                result = await hub.list_video_renders(
                    telegram_user_id, limit=10, cursor=argument or None
                )
            except ValueError:
                return "نشانگر صفحه‌بندی رندر معتبر نیست؛ مقدار دریافتی از Hub را بدون تغییر ارسال کن."
            except HubClientError as exc:
                if exc.status_code == 422:
                    return "نشانگر صفحه‌بندی رندر منقضی یا نامعتبر است؛ فهرست را از صفحه اول باز کن."
                raise
            return _format_result({
                **result,
                "render_kind": "deterministic_ffmpeg",
            })

        if command == "/videorendercheck":
            if not argument:
                return "روش استفاده: /videorendercheck DRAFT_ID"
            try:
                draft_id = str(UUID(argument))
            except ValueError:
                return "شناسه Draft باید یک UUID معتبر باشد."
            try:
                result = await hub.preflight_video_render(telegram_user_id, draft_id)
            except HubClientError as exc:
                if exc.status_code == 404:
                    return "Draft پیدا نشد یا متعلق به حساب متصل نیست."
                if exc.status_code == 422:
                    return "شناسه Draft یا وضعیت Timeline معتبر نیست."
                raise
            checks = result.get("checks")
            if not isinstance(checks, list):
                return "Hub نتیجه معتبرِ پیش‌بررسی برنگرداند."
            labels = {
                "timeline_integrity": "یکپارچگی Timeline",
                "analysis_completed": "تکمیل تحلیل",
                "source_bounds": "محدوده و مالکیت منابع",
                "source_files": "فایل‌های منبع",
                "ffmpeg_available": "FFmpeg",
                "ffprobe_available": "FFprobe",
                "output_storage": "ذخیره‌سازی خروجی",
                "disk_space": "فضای دیسک",
            }
            statuses = {"pass": "موفق", "warning": "هشدار", "fail": "ناموفق"}
            lines = [
                "پیش‌بررسی رندر محلی",
                "وضعیت: " + ("آماده برای ثبت جداگانه" if result.get("ready") is True else "نیازمند رفع مانع"),
                "هیچ Job، رندر یا درخواست Provider آغاز نشد."
            ]
            for check in checks[:12]:
                if not isinstance(check, dict):
                    continue
                code = check.get("code")
                status = check.get("status")
                detail = check.get("detail")
                lines.append(
                    (labels.get(code, str(code)[:60]))
                    + ": " + statuses.get(status, "نامشخص")
                    + (" — " + detail[:180] if isinstance(detail, str) and detail else "")
                )
            if result.get("warnings"):
                lines.append("هشدارها مانع قطعی نیستند؛ Worker پیش از اجرا دوباره بررسی می‌کند.")
            lines.append("این نتیجه لحظه‌ای است و جایگزین بررسی نهایی Worker نمی‌شود.")
            return "\n".join(lines)
        if command == "/videorender":
            if not argument:
                return "روش استفاده: /videorender DRAFT_ID"
            try:
                draft_id = str(UUID(argument))
            except ValueError:
                return "شناسه Draft باید یک UUID معتبر باشد."
            try:
                readiness = await hub.preflight_video_render_for_submit(
                    telegram_user_id, draft_id
                )
            except HubClientError as exc:
                if exc.status_code == 404:
                    return "Draft پیدا نشد یا متعلق به حساب متصل نیست."
                if exc.status_code == 422:
                    return "Timeline برای رندر آماده نیست."
                raise
            if readiness.get("ready") is not True:
                failed_checks = [
                    item for item in readiness.get("checks", [])
                    if isinstance(item, dict) and item.get("status") == "fail"
                ]
                lines = ["رندر ثبت نشد؛ پیش‌بررسی محلی مانع اجرا شد."]
                for item in failed_checks[:8]:
                    lines.append(
                        str(item.get("code", "check"))[:60]
                        + " — "
                        + str(item.get("detail", "پیش‌نیاز ناموفق"))[:180]
                    )
                lines.append("هیچ Job یا پردازش Provider ایجاد نشد.")
                return "\n".join(lines)
            idempotency_key = f"el-ai:{telegram_user_id}:{update_id}:video-render"
            try:
                result = await hub.submit_video_render(
                    telegram_user_id,
                    draft_id,
                    idempotency_key=idempotency_key,
                )
            except HubClientError as exc:
                if exc.status_code == 404:
                    return "Draft پیدا نشد یا متعلق به حساب متصل نیست."
                if exc.status_code == 409:
                    return "Timeline این Draft هنوز برای رندر آماده نشده یا نسخه آن تغییر کرده است؛ ابتدا آن را در داشبورد Hub آماده و ذخیره کن."
                if exc.status_code == 422:
                    return "Timeline یا کلید درخواست رندر معتبر نیست؛ Draft را در Hub دوباره بررسی کن."
                raise
            return _format_result({
                **result,
                "render_kind": "deterministic_ffmpeg",
                "preflight_warnings": readiness.get("warnings", []),
                "note": "این رندر قطعی و محلی با FFmpeg است؛ مدل مولد یا سرویس ابری فراخوانی نمی‌شود. فایل خروجی در داشبورد Hub قابل دانلود است.",
            })
        if command == "/videorenderstatus":
            if not argument:
                return "روش استفاده: /videorenderstatus RENDER_ID"
            try:
                render_id = str(UUID(argument))
            except ValueError:
                return "شناسه رندر باید یک UUID معتبر باشد."
            try:
                result = await hub.get_video_render(telegram_user_id, render_id)
            except HubClientError as exc:
                if exc.status_code == 404:
                    return "رندر پیدا نشد یا متعلق به حساب متصل نیست."
                raise
            rendered = _format_result(result)
            if result.get("output_available") is True:
                rendered += "\n\nفایل MP4 خصوصی در داشبورد Hub قابل دانلود است."
            return rendered

        if command == "/videorenderdownload":
            if not argument:
                return "روش استفاده: /videorenderdownload RENDER_ID"
            try:
                render_id = str(UUID(argument))
            except ValueError:
                return "شناسه رندر باید یک UUID معتبر باشد."
            if api is None or chat_id is None:
                return "ارسال فایل در این محیط تلگرام فعال نیست."
            try:
                video = await hub.download_video_render(telegram_user_id, render_id)
            except HubClientError as exc:
                if exc.status_code == 404:
                    return "رندر پیدا نشد یا متعلق به حساب متصل نیست."
                if exc.status_code == 409:
                    return "رندر هنوز تکمیل نشده است؛ پس از وضعیت completed دوباره تلاش کن."
                if exc.status_code == 413:
                    return "حجم فایل از سقف ارسال تلگرام بیشتر است؛ آن را از داشبورد خصوصی Hub دریافت کن."
                raise
            await api.send_video(
                chat_id,
                video,
                filename=f"render-{render_id}.mp4",
                caption="رندر قطعی محلی FFmpeg · فایل خصوصی حساب متصل",
            )
            return "فایل MP4 آماده و در همین گفت‌وگوی خصوصی ارسال شد."
        if command == "/videorendercancel":
            if not argument:
                return "روش استفاده: /videorendercancel RENDER_ID"
            try:
                render_id = str(UUID(argument))
            except ValueError:
                return "شناسه رندر باید یک UUID معتبر باشد."
            try:
                return _format_result(await hub.cancel_video_render(telegram_user_id, render_id))
            except HubClientError as exc:
                if exc.status_code == 404:
                    return "رندر پیدا نشد یا متعلق به حساب متصل نیست."
                raise

        if command == "/openmontageimport":
            return (
                "روش استفاده: یک فایل MP4 را به‌صورت Document با Caption زیر ارسال کن:\n"
                "/openmontageimport CONTENT_DRAFT_ID\n"
                "این عملیات به مجوز مستقل video:write نیاز دارد و فقط Draft تلگرامی را به‌روزرسانی می‌کند."
            )

        if command == "/openmontage":
            if not argument:
                return "روش استفاده: /openmontage CONTENT_DRAFT_ID"
            try:
                draft_id = str(UUID(argument))
            except ValueError:
                return "شناسه پیش‌نویس محتوا باید یک UUID معتبر باشد."
            if api is None or chat_id is None:
                return "ارسال فایل در این محیط تلگرام فعال نیست."
            try:
                handoff = await hub.download_openmontage_handoff(
                    telegram_user_id, draft_id
                )
            except HubClientError as exc:
                if exc.status_code == 403:
                    return "مجوز video:read برای این ربات فعال نیست."
                if exc.status_code == 404:
                    return "پیش‌نویس ویدیویی پیدا نشد یا متعلق به حساب متصل نیست."
                if exc.status_code == 409:
                    return "رسانهٔ پیوست‌شده معتبر نیست یا دیگر در دسترس نیست."
                if exc.status_code == 413:
                    return "بسته از سقف ارسال تلگرام بزرگ‌تر است؛ آن را از داشبورد خصوصی Hub دریافت کن."
                if exc.status_code == 422:
                    return "این پیش‌نویس از نوع ویدیویی پشتیبانی‌شده نیست."
                raise
            await api.send_document(
                chat_id,
                handoff,
                filename=f"openmontage-{draft_id[:8]}.zip",
                caption="بستهٔ تحویل تولید محتوا به OpenMontage · بدون اجرای خودکار یا مجوز انتشار",
            )
            return "بستهٔ تحویل OpenMontage در همین گفت‌وگوی خصوصی ارسال شد."

        if command == "/videoscenes":
            parts = argument.split()
            if not parts or len(parts) > 3:
                return "روش استفاده: /videoscenes ASSET_ID [THRESHOLD] [MAX_CHANGES]"
            try:
                asset_id = str(UUID(parts[0]))
                threshold = float(parts[1]) if len(parts) >= 2 else 0.30
                max_changes = int(parts[2]) if len(parts) >= 3 else 24
            except ValueError:
                return "شناسه فایل، آستانه یا تعداد برش‌ها معتبر نیست."
            if not 0.05 <= threshold <= 0.95:
                return "آستانه تشخیص باید بین 0.05 و 0.95 باشد."
            if not 1 <= max_changes <= 24:
                return "حداکثر تعداد برش باید بین 1 و 24 باشد."
            try:
                result = await hub.submit_video_scene_job(
                    telegram_user_id,
                    asset_id,
                    threshold=threshold,
                    max_scene_changes=max_changes,
                    idempotency_key=f"el-ai:{telegram_user_id}:{update_id}:video-scene",
                )
            except HubClientError as exc:
                if exc.status_code == 403:
                    return "مجوز video:analyze برای این ربات فعال نیست؛ مالک باید آن را صریحاً در مجوزهای اتصال Hub اعطا کند."
                if exc.status_code == 404:
                    return "فایل ویدئو پیدا نشد یا متعلق به حساب متصل نیست."
                if exc.status_code == 415:
                    return "فقط فایل MP4 یا QuickTime برای تشخیص برش پشتیبانی می‌شود."
                if exc.status_code == 429:
                    return "ظرفیت تحلیل صحنه موقتاً پر است؛ بعداً دوباره تلاش کن."
                raise
            return _format_result({
                **result,
                "analysis_kind": "local_ffmpeg_scene_cut_detection",
                "note": "فقط زمان‌های احتمالی برش صحنه استخراج می‌شوند؛ تحلیل معنایی یا Provider خارجی اجرا نمی‌شود.",
            })

        if command == "/videoscenestatus":
            if not argument:
                return "روش استفاده: /videoscenestatus JOB_ID"
            try:
                job_id = str(UUID(argument))
            except ValueError:
                return "شناسه تحلیل صحنه باید یک UUID معتبر باشد."
            try:
                return _format_result(await hub.get_video_scene_job(telegram_user_id, job_id))
            except HubClientError as exc:
                if exc.status_code == 403:
                    return "مجوز video:read برای این ربات فعال نیست."
                if exc.status_code == 404:
                    return "تحلیل صحنه پیدا نشد یا متعلق به حساب متصل نیست."
                raise

        if command == "/videoscenecancel":
            if not argument:
                return "روش استفاده: /videoscenecancel JOB_ID"
            try:
                job_id = str(UUID(argument))
            except ValueError:
                return "شناسه تحلیل صحنه باید یک UUID معتبر باشد."
            try:
                return _format_result(await hub.cancel_video_scene_job(telegram_user_id, job_id))
            except HubClientError as exc:
                if exc.status_code == 403:
                    return "مجوز video:cancel برای این ربات فعال نیست."
                if exc.status_code == 404:
                    return "تحلیل صحنه پیدا نشد یا متعلق به حساب متصل نیست."
                if exc.status_code == 409:
                    return "وضعیت تحلیل تغییر کرده یا عملیات قبلاً پایان یافته است."
                raise

        if command == "/videoscenehistory":
            try:
                page = await hub.list_video_scene_jobs(
                    telegram_user_id,
                    limit=10,
                    cursor=argument or None,
                )
            except HubClientError as exc:
                if exc.status_code == 403:
                    return "مجوز video:read برای این ربات فعال نیست."
                raise
            return _format_result({
                "items": page.get("items", []),
                "count": page.get("count", 0),
                "has_more": page.get("has_more", False),
                "next_cursor": page.get("next_cursor"),
                "hint": "برای صفحه بعدی، /videoscenehistory را همراه next_cursor اجرا کن.",
            })

        if command == "/videosceneexport":
            if not argument:
                return "روش استفاده: /videosceneexport JOB_ID"
            try:
                job_id = str(UUID(argument))
            except ValueError:
                return "شناسه تحلیل صحنه باید یک UUID معتبر باشد."
            try:
                job = await hub.get_video_scene_job(telegram_user_id, job_id)
            except HubClientError as exc:
                if exc.status_code == 403:
                    return "مجوز video:read برای این ربات فعال نیست."
                if exc.status_code == 404:
                    return "تحلیل صحنه پیدا نشد یا متعلق به حساب متصل نیست."
                raise
            result = job.get("result")
            starts = result.get("scene_start_times") if isinstance(result, dict) else None
            if job.get("status") != "succeeded" or not isinstance(starts, list):
                return "خروجی CSV فقط پس از موفقیت تحلیل در دسترس است."
            rows = ["scene_index,start_seconds"]
            for index, value in enumerate(starts, start=1):
                if isinstance(value, bool) or not isinstance(value, (int, float)):
                    return "داده زمان‌بندی خروجی معتبر نیست."
                seconds = float(value)
                if not 0 <= seconds <= 60:
                    return "داده زمان‌بندی خروجی خارج از محدوده مجاز است."
                rows.append(f"{index},{seconds:.3f}")
            csv_content = "\ufeff" + "\n".join(rows) + "\n"
            if api is not None and chat_id is not None:
                await api.send_document(
                    chat_id,
                    csv_content.encode("utf-8"),
                    filename=f"scene-times-{job_id[:8]}.csv",
                    caption=f"زمان‌های شروع صحنه · {job_id[:8]}",
                )
                return ""
            return "CSV زمان‌های شروع صحنه:\n" + "\n".join(rows)
    except HubClientError:
        return "درخواست Hub ناموفق بود یا مجوز لازم وجود ندارد. وضعیت اتصال و Scopeها را بررسی کن."
    return None

PUBLIC_BOT_COMMANDS = (
    {"command": "start", "description": "شروع گفتگو"},
    {"command": "help", "description": "راهنمای امکانات"},
    {"command": "draw", "description": "تولید تصویر با هوش مصنوعی"},
    {"command": "poll", "description": "ساخت نظرسنجی"},
    {"command": "quiz", "description": "ساخت آزمون"},
    {"command": "irnid", "description": "اعتبارسنجی رقم کنترلی کد ملی"},
    {"command": "zipinfo", "description": "گزارش امن محتوای فایل ZIP"},
    {"command": "pdfcompress", "description": "فشرده‌سازی فایل PDF پیوست‌شده"},
    {"command": "ocr", "description": "استخراج متن فارسی و انگلیسی از تصویر"},
    {"command": "qr", "description": "خواندن QR و بارکد از تصویر"},
    {"command": "gray", "description": "تبدیل تصویر به خاکستری"},
    {"command": "blur", "description": "محوکردن محدود تصویر"},
    {"command": "sharpen", "description": "افزایش وضوح محدود تصویر"},
    {"command": "rotate", "description": "چرخاندن تصویر ۹۰، ۱۸۰ یا ۲۷۰ درجه"},
    {"command": "webp", "description": "تبدیل GIF متحرک به WebP"},
    {"command": "wordle", "description": "بازی روزانهٔ واژهٔ فارسی"},
    {"command": "trivia", "description": "مسابقهٔ دانستنی روزانه"},
    {"command": "profile", "description": "پروفایل و سطح کاربری"},
    {"command": "achievements", "description": "دستاوردهای بازشده"},
    {"command": "leaderboard", "description": "جدول رتبه‌بندی ناشناس"},
    {"command": "export", "description": "خروجی JSON داده‌های محلی حساب شما"},
)
OWNER_BOT_COMMANDS = (
    *PUBLIC_BOT_COMMANDS,
    {"command": "analyze", "description": "استخراج و تحلیل امن متن فایل PDF، تصویر، ZIP و UTF-8"},
    {"command": "shelf", "description": "کتابخانه محلی رمزگذاری‌شده فایل‌ها"},
    {"command": "owner", "description": "بررسی دسترسی مالک"},
    {"command": "doctor", "description": "بررسی امن تنظیمات و آمادگی اجرا"},
    {"command": "pairinfo", "description": "شناسه اتصال امن Hub"},
    {"command": "pair", "description": "اتصال امن به Hub"},
    {"command": "hub", "description": "وضعیت اتصال Hub"},
    {"command": "tools", "description": "کاتالوگ فقط‌خواندنی ابزارهای Hub"},
    {"command": "models", "description": "فهرست فقط‌خواندنی مدل‌ها و ارائه‌دهندگان Hub"},
    {"command": "devices", "description": "مشاهدهٔ دستگاه‌های جفت‌شده با HUB"},
    {"command": "deviceopen", "description": "ثبت درخواست اجرای برنامهٔ ازپیش‌مجاز روی دستگاه"},
    {"command": "devicestatus", "description": "مشاهدهٔ وضعیت درخواست دستگاه"},
    {"command": "capabilities", "description": "وضعیت رجیستری قابلیت‌های درخواستی EL_AI"},
    {"command": "tasks", "description": "فهرست وظایف"},
    {"command": "todo", "description": "مدیریت فهرست کارهای شخصی"},
    {"command": "pomodoro", "description": "تایمر تمرکز پومودورو"},
    {"command": "bookmark", "description": "مدیریت نشانک‌های شخصی"},
    {"command": "habit", "description": "پیگیری عادت‌های روزانه"},
    {"command": "preferences", "description": "تنظیمات پروفایل شخصی با رضایت صریح"},
    {"command": "session", "description": "تاریخچه و نشست‌های گفت‌وگوی خصوصی با رضایت صریح"},
    {"command": "context", "description": "بازیابی شواهد حافظه و دانش خصوصی با مجوز مستقل"},
    {"command": "remind", "description": "ساخت یادآور شخصی"},
    {"command": "reminders", "description": "فهرست یادآورهای فعال"},
    {"command": "memory", "description": "جست‌وجوی حافظه"},
    {"command": "note", "description": "ذخیره یادداشت در حافظه خصوصی"},
    {"command": "notes", "description": "فهرست یادداشت‌های خصوصی"},
    {"command": "memoryentry", "description": "مشاهده یک یادداشت حافظه"},
    {"command": "memoryapprove", "description": "تأیید صریح یک یادداشت حافظه"},
    {"command": "memorydream", "description": "بازبینی تکراری‌های حافظه"},
    {"command": "memorycheck", "description": "اعتبارسنجی و بررسی تناقض حافظه"},
    {"command": "task", "description": "ثبت وظیفه"},
    {"command": "taskstatus", "description": "وضعیت یک وظیفه"},
    {"command": "taskprogress", "description": "گزارش پیشرفت و رویدادهای اخیر وظیفه"},
    {"command": "taskplan", "description": "ساخت پیش‌نمایش طرح چندمرحله‌ای"},
    {"command": "intent", "description": "تحلیل ساختاریافتهٔ هدف و محدودیت‌ها"},
    {"command": "agentplan", "description": "ساخت طرح چندمرحله‌ای با هوش مصنوعی"},
    {"command": "taskplanrun", "description": "ثبت صریح مراحل طرح در Hub"},
    {"command": "taskplans", "description": "فهرست طرح‌های ذخیره‌شده"},
    {"command": "taskplanstatus", "description": "وضعیت همه مراحل یک طرح"},
    {"command": "taskplanwatch", "description": "پایش گروهی مراحل فعال یک طرح"},
    {"command": "taskplancancel", "description": "لغو گروهی مراحل لغوپذیر یک طرح"},
    {"command": "taskplanpause", "description": "مکث ارسال مراحل جدید یک طرح"},
    {"command": "taskplanresume", "description": "ادامه صریح طرح مکث‌شده"},
    {"command": "taskplanspauseall", "description": "توقف ارسال مرحله‌های همه طرح‌های مالک"},
    {"command": "taskplansresumeall", "description": "ادامه ارسال مرحله‌های طرح‌های مالک"},
    {"command": "taskplanevaluate", "description": "ارزیابی فقط‌خواندنی شواهد نتایج طرح"},
    {"command": "taskplanaccept", "description": "پذیرش صریح یک معیار پس از بررسی شواهد"},
    {"command": "taskplanreject", "description": "رد صریح یک معیار همراه با دلیل"},
    {"command": "taskhistory", "description": "تاریخچه صفحه‌بندی‌شده یک وظیفه"},
    {"command": "taskwatch", "description": "اعلان تغییر وضعیت وظیفه"},
    {"command": "taskunwatch", "description": "توقف اعلان‌های وظیفه"},
    {"command": "taskwatches", "description": "فهرست پایش‌های فعال"},
    {"command": "taskresult", "description": "نتیجه نهایی وظیفه"},
    {"command": "taskcancel", "description": "لغو وظیفه در صف"},
    {"command": "videoproviders", "description": "وضعیت ارائه‌دهندگان ویدئو"},
    {"command": "videoroute", "description": "پیش‌نمایش مسیر امن تولید ویدئو"},
    {"command": "videohistory", "description": "تاریخچه تولید ویدئو"},
    {"command": "videostatus", "description": "وضعیت یک تولید ویدئو"},
    {"command": "videocancel", "description": "لغو تولید ویدئوی در صف"},
    {"command": "videodrafts", "description": "فهرست Draftهای آماده رندر"},
    {"command": "videorenders", "description": "تاریخچه رندرهای محلی"},
    {"command": "videorendercheck", "description": "بررسی آمادگی رندر محلی"},
    {"command": "videorender", "description": "ثبت رندر قطعی محلی FFmpeg"},
    {"command": "videorenderstatus", "description": "وضعیت رندر محلی"},
    {"command": "videorenderdownload", "description": "دریافت فایل MP4 در تلگرام"},
    {"command": "videorendercancel", "description": "لغو رندر محلی"},
    {"command": "videoscenes", "description": "شروع تحلیل برش‌های ویدئو"},
    {"command": "videoscenestatus", "description": "وضعیت تحلیل صحنه"},
    {"command": "videoscenecancel", "description": "لغو تحلیل صحنه"},
    {"command": "videoscenehistory", "description": "تاریخچه تحلیل صحنه"},
    {"command": "videosceneexport", "description": "خروجی CSV زمان‌های صحنه"},
    {"command": "openmontage", "description": "بستهٔ تحویل پیش‌نویس ویدیو به OpenMontage"},
    {"command": "openmontageimport", "description": "اتصال MP4 خروجی OpenMontage به Draft"},
    {"command": "health", "description": "سلامت و آمار ربات"},
    {"command": "analytics", "description": "گزارش تجمیعی استفاده، فقط مالک"},
    {"command": "site", "description": "پرسش از دانش سایت"},
)


async def _register_command_menu(api: TelegramBotAPI, owner_ids: set[int] | frozenset[int]) -> None:
    """Publish public commands globally and owner-only commands per private chat."""
    await api.set_my_commands(
        list(PUBLIC_BOT_COMMANDS),
        scope={"type": "all_private_chats"},
    )
    for owner_id in sorted(owner_ids):
        try:
            await api.set_my_commands(
                list(OWNER_BOT_COMMANDS),
                scope={"type": "chat", "chat_id": owner_id},
            )
        except TelegramAPIError:
            LOGGER.warning(
                "Owner-specific command menu registration failed; continuing with other chats"
            )


def _bridge_update_id(job: BridgeJob) -> int:
    """Convert the unique edge job UUID into a stable integer idempotency seed."""
    return UUID(job.job_id).int


SUPPORTED_BRIDGE_MEDIA_KINDS = frozenset({"document", "photo", "audio", "voice"})


def _is_supported_bridge_media_kind(value: object) -> bool:
    """Accept only the four explicitly supported owner-private Telegram media fields."""
    return isinstance(value, str) and value in SUPPORTED_BRIDGE_MEDIA_KINDS


def _bridge_audio_processing_caption(caption: str, media_kind: str) -> str:
    """Apply the spatial effect by default to Telegram audio and voice bridge jobs."""
    if media_kind not in {"audio", "voice"}:
        return caption
    parts = caption.strip().split(maxsplit=1)
    command = parts[0].split("@", 1)[0].lower() if parts else ""
    return caption if command == "/spatial" else "/spatial"


def _bridge_job_command(job: BridgeJob, owner_ids: frozenset[int]) -> str | None:
    """Translate only the edge Worker's documented, owner-scoped bridge payloads."""
    if job.telegram_user_id not in owner_ids or job.chat_id != job.telegram_user_id:
        return None
    payload = job.payload
    command = payload.get("command")
    if not isinstance(command, str):
        return None
    if command in {"status", "tasks"} and set(payload) == {"command"}:
        return "/hub" if command == "status" else "/tasks"
    if command == "pair" and set(payload) == {"command", "pairing_code"}:
        code = payload.get("pairing_code")
        if (
            isinstance(code, str)
            and 32 <= len(code) <= 128
            and code == code.strip()
            and not any(character.isspace() for character in code)
        ):
            return f"/pair {code}"
    if command == "dispatch" and set(payload) == {"command", "text"}:
        text = payload.get("text")
        if not isinstance(text, str) or not text or text != text.strip():
            return None
        try:
            text.encode("utf-8")
            utf16_length = len(text.encode("utf-16-le")) // 2
        except UnicodeEncodeError:
            return None
        if utf16_length > 4096 or any(
            ord(character) < 0x20 or ord(character) == 0x7F
            for character in text
        ):
            return None
        command_parts = text.split(maxsplit=1)
        if not command_parts:
            return None
        command_name = command_parts[0].split("@", 1)[0].lower()
        if command_name not in (BRIDGE_OWNER_COMMANDS | BRIDGE_AGENT_COMMANDS):
            return None
        return text
    return None


async def _run_cloudflare_bridge(settings: Settings) -> None:
    """Consume the edge queue without starting a second Telegram polling connection."""
    if not settings.telegram_bridge_url or not settings.telegram_bridge_shared_secret:
        raise SystemExit("Cloudflare bridge configuration is incomplete")
    if settings.telegram_transport != "cloudflare_bridge":
        raise SystemExit("Cloudflare bridge runtime was selected without bridge mode")
    if not settings.hub_integration_enabled and not settings.local_agent_control_enabled:
        LOGGER.info(
            "Hub and local Agent adapters are disabled; the signed file-processing bridge remains available"
        )

    hub: HubClient | None = None
    task_plans: TaskPlanStore | None = None
    if settings.hub_integration_enabled:
        try:
            client_id = load_or_create_client_id(settings.state_dir)
            hub = _build_hub_client(settings, client_id)
        except Exception:  # noqa: BLE001 - Hub failure must not stop the independent edge bot
            LOGGER.warning("Hub bridge adapter is unavailable; local Agent routing remains independent")
            hub = None
        if hub is not None:
            task_plans = TaskPlanStore(settings.state_dir / "task-plans.json")
            try:
                task_plans.load()
            except TaskPlanError:
                LOGGER.warning("Stored Hub task-plan state is unavailable; task-plan automation is disabled")
                task_plans = None

    hub_status_cache: dict[str, object] = {"checked_monotonic": 0.0, "value": None}

    async def read_hub_status() -> dict[str, object]:
        """Return a cached, non-secret Hub pairing projection for the signed edge heartbeat."""
        now_monotonic = time.monotonic()
        cached = hub_status_cache.get("value")
        checked_monotonic = hub_status_cache.get("checked_monotonic")
        if isinstance(cached, dict) and isinstance(checked_monotonic, (int, float)) and now_monotonic - checked_monotonic < 30:
            return cached

        status = "disabled" if not settings.hub_integration_enabled else "unavailable"
        scopes: list[str] = []
        if hub is not None and len(settings.owner_ids) == 1:
            try:
                result = await hub.status(settings.owner_ids[0])
                raw_scopes = result.get("scopes")
                if (
                    result.get("status") == "authenticated"
                    and isinstance(raw_scopes, list)
                    and all(isinstance(scope, str) for scope in raw_scopes)
                    and len(raw_scopes) == len(set(raw_scopes))
                    and "status:read" in raw_scopes
                ):
                    status = "authenticated"
                    scopes = sorted(raw_scopes)
                else:
                    status = "unavailable"
            except HubNotPairedError:
                status = "not_paired"
            except HubClientError as exc:
                status = "scope_missing" if exc.status_code == 403 else "unavailable"
            except Exception:  # noqa: BLE001 - status telemetry must not stop queue polling
                status = "unavailable"

        snapshot = {"status": status, "scopes": scopes, "checked_at": int(time.time())}
        hub_status_cache["checked_monotonic"] = now_monotonic
        hub_status_cache["value"] = snapshot
        return snapshot

    bridge = TelegramBridgeClient(
        settings.telegram_bridge_url,
        settings.telegram_bridge_shared_secret,
        timeout_seconds=settings.telegram_bridge_timeout_seconds,
        status_provider=read_hub_status,
    )

    async def handle_job(job: BridgeJob) -> str:
        if job.payload.get("command") == "file":
            if job.file_output_delivered:
                return (
                    "فایل نتیجهٔ این درخواست قبلاً با موفقیت ارسال شده است؛ "
                    "برای جلوگیری از ارسال دوباره، فقط وضعیت نهایی ثبت می‌شود."
                )
            expected_keys = {"command", "file_id", "file_size", "caption", "media_kind"}
            allowed_payload_keys = {frozenset(expected_keys), frozenset(expected_keys | {"effect_profile"})}
            effect_profile = job.payload.get("effect_profile")
            file_id = job.payload.get("file_id")
            file_size = job.payload.get("file_size")
            caption = job.payload.get("caption")
            media_kind = job.payload.get("media_kind")
            if (
                frozenset(job.payload) not in allowed_payload_keys
                or (
                    "effect_profile" in job.payload
                    and (
                        not isinstance(effect_profile, str)
                        or effect_profile not in {"3d", "8d"}
                    )
                )
                or job.telegram_user_id not in settings.owner_ids
                or job.chat_id != job.telegram_user_id
                or not isinstance(file_id, str)
                or not 1 <= len(file_id) <= 1024
                or file_id != file_id.strip()
                or any(character.isspace() or ord(character) < 33 or ord(character) == 127 for character in file_id)
                or (file_size is not None and (
                    isinstance(file_size, bool)
                    or not isinstance(file_size, int)
                    or not 0 <= file_size <= 20_000_000
                ))
                or not isinstance(caption, str)
                or not _is_supported_bridge_media_kind(media_kind)
            ):
                return "درخواست فایل معتبر یا مجاز نیست؛ فایل پردازش نشد."

            openmontage_draft_id = None
            if has_openmontage_import_command(caption):
                if media_kind != "document":
                    return "برای OpenMontage، فایل MP4 را به‌صورت Telegram Document بفرست."
                try:
                    openmontage_draft_id = parse_openmontage_import_caption(caption)
                except OpenMontageImportError:
                    return "کپشن نامعتبر است؛ از /openmontageimport CONTENT_DRAFT_ID همراه یک UUID معتبر استفاده کن."

            try:
                payload = await bridge.download_file(job)
            except TelegramBridgeError as exc:
                if exc.status_code == 413:
                    return "حجم فایل از سقف امن دانلود بیشتر است؛ فایل پردازش نشد."
                raise

            if openmontage_draft_id is not None:
                if hub is None:
                    return "اتصال HUB فعال نیست؛ فایل در Media Library ذخیره نشد."
                try:
                    imported = await import_openmontage_bytes(
                        hub,
                        telegram_user_id=job.telegram_user_id,
                        draft_id=openmontage_draft_id,
                        update_id=_bridge_update_id(job),
                        content=payload,
                    )
                except OpenMontageImportError:
                    return "فایل معتبر MP4 زیر سقف ۲۰ مگابایت ارسال کن؛ هیچ فایلی در HUB ذخیره نشد."
                except HubClientError as exc:
                    if exc.status_code == 403:
                        return "مجوز مستقل video:write برای این ربات فعال نیست."
                    if exc.status_code == 404:
                        return "پیش‌نویس محتوا پیدا نشد یا متعلق به حساب متصل نیست."
                    if exc.status_code == 409:
                        return "این Draft برای پیوست رسانه واجد شرایط نیست یا نسخهٔ آن تغییر کرده است."
                    if exc.status_code == 413:
                        return "حجم MP4 از سقف مجاز HUB بیشتر است."
                    if exc.status_code == 415:
                        return "فقط فایل MP4 معتبر پذیرفته می‌شود."
                    if exc.status_code == 422:
                        return "نوع یا وضعیت Draft از واردسازی OpenMontage پشتیبانی نمی‌کند."
                    if exc.status_code == 429:
                        return "ظرفیت واردسازی موقتاً پر است؛ بعداً دوباره تلاش کن."
                    raise
                return format_openmontage_import_response(imported)

            # Image OCR and PDF transforms are CPU/blocking operations. Keep
            # them off the event loop so the lease heartbeat can continue.
            processing_caption = (
                "/spatial"
                if effect_profile is not None
                else _bridge_audio_processing_caption(caption, media_kind)
            )
            result = await asyncio.to_thread(
                process_attachment_bytes,
                payload,
                update_id=_bridge_update_id(job),
                caption=processing_caption,
                hrtf_sofa_path=settings.hrtf_sofa_path,
                is_owner=job.telegram_user_id in settings.owner_ids,
                effect_profile=effect_profile,
            )
            if result.document is not None:
                delivered = await bridge.deliver_document(
                    job,
                    result.document,
                    filename=result.filename or f"output-{_bridge_update_id(job)}.bin",
                    caption=result.caption or "فایل پردازش‌شده",
                )
                if delivered:
                    return "فایل با موفقیت پردازش و در همین گفتگو ارسال شد."
                return (
                    "یک خروجی برای این درخواست قبلاً ثبت شده است؛ "
                    "برای جلوگیری از ارسال تکراری، فایل دیگری فرستاده نشد."
                )
            return result.message or "پردازش فایل به نتیجه‌ای نرسید."

        command_text = _bridge_job_command(job, settings.owner_ids)
        if command_text is None:
            return "درخواست نامعتبر یا فاقد مجوز است؛ فقط فرمان‌های مجاز مالک پذیرفته می‌شوند."

        command_name = command_text.split(maxsplit=1)[0].split("@", 1)[0].lower()
        if command_name == "/openmontage":
            if job.file_output_delivered:
                return "بستهٔ OpenMontage این درخواست قبلاً ارسال شده است؛ برای جلوگیری از ارسال دوباره، خروجی دیگری تولید نشد."
            if hub is None:
                return "اتصال HUB فعال نیست؛ بستهٔ OpenMontage دریافت نشد."
            parts = command_text.split(maxsplit=1)
            if len(parts) != 2:
                return "روش استفاده: /openmontage CONTENT_DRAFT_ID"
            try:
                draft_id = str(UUID(parts[1].strip()))
            except ValueError:
                return "شناسهٔ Draft باید یک UUID معتبر باشد."
            try:
                handoff = await hub.download_openmontage_handoff(
                    job.telegram_user_id, draft_id
                )
            except HubClientError as exc:
                if exc.status_code == 403:
                    return "مجوز video:read برای این ربات فعال نیست."
                if exc.status_code == 404:
                    return "پیش‌نویس ویدیویی پیدا نشد یا متعلق به حساب متصل نیست."
                if exc.status_code == 409:
                    return "رسانهٔ پیوست‌شده معتبر نیست یا دیگر در دسترس نیست."
                if exc.status_code == 413:
                    return "بسته از سقف انتقال امن ۲۰ مگابایت بزرگ‌تر است؛ آن را از داشبورد خصوصی HUB دریافت کن."
                if exc.status_code == 422:
                    return "این پیش‌نویس از نوع ویدیویی پشتیبانی‌شده نیست."
                raise
            try:
                delivered = await bridge.deliver_document(
                    job,
                    handoff,
                    filename=f"openmontage-{draft_id[:8]}.zip",
                    caption="بستهٔ تحویل تولید محتوا به OpenMontage · بدون اجرای خودکار یا مجوز انتشار",
                )
            except ValueError:
                return "بسته از سقف انتقال امن ۲۰ مگابایت بزرگ‌تر است؛ آن را از داشبورد خصوصی HUB دریافت کن."
            if delivered:
                return "بستهٔ تحویل OpenMontage در همین گفت‌وگوی خصوصی ارسال شد."
            return "بستهٔ OpenMontage قبلاً برای این درخواست ارسال شده است؛ فایل تکراری فرستاده نشد."

        if command_name in BRIDGE_AGENT_COMMANDS:
            if not settings.local_agent_control_enabled:
                return "اتصال محلی EL_AGENT غیرفعال است؛ هیچ عملیاتی روی رایانه انجام نشد."
            try:
                local_agent = LocalAgentClient(settings.local_agent_api_base_url)
            except LocalAgentError:
                return await handle_owner_local_agent_command(None, command_text)
            try:
                return await handle_owner_local_agent_command(local_agent, command_text)
            finally:
                await local_agent.close()

        response = await _owner_hub_command(
            command_text,
            telegram_user_id=job.telegram_user_id,
            update_id=_bridge_update_id(job),
            hub=hub,
            settings=settings,
            task_plans=task_plans,
        )
        return response or "این فرمان در Bridge پشتیبانی نمی‌شود."

    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, stop.set)
        except (NotImplementedError, RuntimeError):
            pass

    async def advance_task_plans_until_stopped() -> None:
        """Advance only Hub plans explicitly started by the owner."""
        if hub is None or task_plans is None:
            return
        while not stop.is_set():
            try:
                events = await advance_ready_plan_steps(hub, task_plans, None, settings.owner_ids)
                submitted = sum(event.kind == "submitted" for event in events)
                blocked = sum(event.kind == "blocked" for event in events)
                if events:
                    LOGGER.info(
                        "Bridge dependency-plan tick completed; submitted=%d blocked=%d",
                        submitted,
                        blocked,
                    )
            except asyncio.CancelledError:
                raise
            except Exception:  # noqa: BLE001 - scheduler failure must not terminate bridge polling
                LOGGER.warning("Bridge dependency-plan tick failed; a later tick will retry")
            try:
                await asyncio.wait_for(stop.wait(), timeout=5.0)
            except TimeoutError:
                continue

    plan_scheduler = asyncio.create_task(advance_task_plans_until_stopped())
    worker = TelegramBridgeWorker(bridge, handle_job)
    try:
        LOGGER.info("Cloudflare Telegram bridge consumer started")
        await worker.run(stop)
    finally:
        stop.set()
        plan_scheduler.cancel()
        await asyncio.gather(plan_scheduler, return_exceptions=True)
        if hub is not None:
            await hub.close()
        LOGGER.info("Cloudflare Telegram bridge consumer stopped")


async def run(settings: Settings) -> None:
    if settings.telegram_transport == "cloudflare_bridge":
        await _run_cloudflare_bridge(settings)
        return
    if settings.telegram_bot_token is None:
        raise SystemExit("TELEGRAM_BOT_TOKEN is required for local polling mode")
    try:
        client_id = load_or_create_client_id(settings.state_dir)
    except InstanceIdentityError as exc:
        raise SystemExit(str(exc)) from exc

    delivery_store = DeliveryStore(settings.state_dir / "telegram-delivery.sqlite3")
    try:
        delivery_store.initialize()
    except DeliveryStoreError as exc:
        raise SystemExit("Stored Telegram delivery state is invalid or inaccessible") from exc

    cursor = UpdateCursor(settings.state_dir / "telegram-update-offset.json")
    try:
        offset = cursor.load()
    except UpdateCursorError as exc:
        raise SystemExit("Stored Telegram update cursor is invalid or inaccessible") from exc

    task_watches = TaskWatchStore(settings.state_dir / "task-watches.json")
    try:
        task_watches.load()
    except TaskWatchError as exc:
        raise SystemExit("Stored Telegram task-watch state is invalid or inaccessible") from exc

    task_plans = TaskPlanStore(settings.state_dir / "task-plans.json")
    try:
        task_plans.load()
    except TaskPlanError as exc:
        raise SystemExit("Stored Telegram task-plan state is invalid or inaccessible") from exc

    pomodoro_store = PomodoroStore(settings.state_dir / "pomodoro.json")
    try:
        pomodoro_store.load()
    except PomodoroError as exc:
        raise SystemExit("Stored Pomodoro state is invalid or inaccessible") from exc

    try:
        file_shelf = FileShelfStore(settings.state_dir / "telegram-file-shelf")
    except FileShelfError:
        LOGGER.warning("Encrypted Telegram file shelf unavailable; owner file-library commands are disabled")
        file_shelf = None

    bookmark_store = BookmarkStore(settings.state_dir / "bookmarks.json")
    try:
        bookmark_store.load()
    except BookmarkError as exc:
        raise SystemExit("Stored bookmark state is invalid or inaccessible") from exc

    habit_store = HabitStore(settings.state_dir / "habits.json")
    try:
        habit_store.load()
    except HabitError as exc:
        raise SystemExit("Stored habit state is invalid or inaccessible") from exc

    personal_profile_store = PersonalProfileStore(settings.state_dir / "personal-profiles.json")
    try:
        personal_profile_store.load()
    except PersonalProfileError as exc:
        raise SystemExit("Stored personal profile state is invalid or inaccessible") from exc

    conversation_store = ConversationStore(
        settings.state_dir / "conversation-sessions.json",
        key_provider=KeyringConversationKeyProvider(client_id),
    )
    try:
        conversation_store.load()
    except ConversationError as exc:
        if "Protected conversation-key storage is unavailable" in str(exc):
            LOGGER.warning(
                "Encrypted conversation history is unavailable; session commands remain disabled until the OS keyring recovers"
            )
        else:
            raise SystemExit(
                "Stored conversation-session state is invalid or inaccessible"
            ) from exc

    reminder_store = ReminderStore(settings.state_dir / "reminders.json")
    try:
        reminder_store.load()
    except ReminderError as exc:
        raise SystemExit("Stored reminder state is invalid or inaccessible") from exc

    wordle_store = WordleStore(settings.state_dir / "wordle.json")
    try:
        wordle_store.load()
    except WordleError as exc:
        raise SystemExit("Stored Wordle state is invalid or inaccessible") from exc

    trivia_store = TriviaStore(settings.state_dir / "trivia.json")
    try:
        trivia_store.load()
    except TriviaError as exc:
        raise SystemExit("Stored trivia state is invalid or inaccessible") from exc

    gamification_store = GamificationStore(settings.state_dir / "gamification.json")
    try:
        gamification_store.load()
    except GamificationError as exc:
        raise SystemExit("Stored gamification state is invalid or inaccessible") from exc

    analytics_store = AnalyticsStore(settings.state_dir / "analytics.json")
    try:
        analytics_store.load()
    except AnalyticsError as exc:
        raise SystemExit("Stored aggregate analytics state is invalid or inaccessible") from exc

    business_connections = BusinessConnectionStore(
        settings.state_dir / "business-connections.json"
    )
    try:
        business_connections.load()
    except BusinessConnectionError as exc:
        raise SystemExit(
            "Stored Telegram Business connection state is invalid or inaccessible"
        ) from exc
    business_processor = BusinessEventProcessor(
        business_connections,
        settings.owner_ids,
    )

    api = TelegramBotAPI(
        settings.telegram_bot_token,
        timeout_seconds=settings.request_timeout_seconds,
    )
    access = AccessController(
        settings.owner_ids,
        public_enabled=settings.public_enabled,
        rate_limit=settings.rate_limit_per_minute,
    )
    router = MessageRouter(access, client_id=client_id)
    hub = _build_hub_client(settings, client_id)
    site = SiteGatewayClient(
        settings.site_public_api_base_url,
        settings.site_public_web_base_url,
        timeout_seconds=min(settings.request_timeout_seconds, 12),
    )
    try:
        image_generator = PollinationsImageClient.from_env()
    except ValueError:
        LOGGER.warning("Pollinations image configuration is invalid; image generation remains disabled")
        image_generator = None
    stop = asyncio.Event()
    pomodoro_scheduler = asyncio.create_task(
        _run_pomodoro_scheduler(api, delivery_store, pomodoro_store, stop)
    )
    reminder_scheduler = asyncio.create_task(
        _run_reminder_scheduler(api, delivery_store, reminder_store, stop)
    )
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, stop.set)
        except NotImplementedError:
            pass

    backoff = 1
    metrics = RuntimeMetrics()
    last_task_watch_poll = 0.0

    try:
        await _register_command_menu(api, settings.owner_ids)
    except TelegramAPIError:
        LOGGER.warning("Telegram command menu registration failed; polling continues")

    try:
        LOGGER.info("Telegram polling started; environment=%s", settings.environment)
        while not stop.is_set():
            try:
                updates = await api.get_updates(
                    offset=offset,
                    timeout=settings.poll_timeout_seconds,
                    include_business_updates=settings.telegram_business_updates_enabled,
                    include_callback_queries=True,
                    include_inline_queries=True,
                )
                metrics.record_poll(len(updates))
                backoff = 1
                for raw_update in updates:
                    try:
                        parsed_update = parse_telegram_update(raw_update)
                    except TelegramUpdateError:
                        LOGGER.warning("Telegram returned an invalid update envelope")
                        raise TelegramAPIError(
                            "Telegram returned an invalid update envelope"
                        ) from None
                    update_id = parsed_update.update_id
                    if parsed_update.business_event is not None:
                        try:
                            business_result = _process_business_update(
                                parsed_update,
                                business_processor,
                            )
                        except BusinessConnectionError:
                            LOGGER.warning(
                                "Telegram Business state could not be stored; update cursor was not advanced"
                            )
                            raise TelegramAPIError(
                                "Telegram Business state could not be stored"
                            ) from None
                        if business_result.status in {
                            "ignored",
                            "rejected",
                            "customer_context_resolved",
                        }:
                            metrics.record_ignored_update()
                        LOGGER.info(
                            "Telegram Business update processed without customer reply: "
                            "event=%s outcome=%s",
                            business_result.event_type,
                            business_result.status,
                        )
                        offset = _advance_update_cursor(cursor, offset, update_id)
                        continue


                    inline_query = parsed_update.inline_query
                    if inline_query is not None:
                        inline_user_id = inline_query["from"]["id"]
                        permitted = access.allow_inline_query(
                            inline_user_id if isinstance(inline_user_id, int) else None
                        )
                        results = (
                            build_inline_results(str(inline_query["query"]))
                            if permitted else []
                        )
                        try:
                            await api.answer_inline_query(
                                str(inline_query["id"]),
                                results,
                                cache_time=0,
                                is_personal=True,
                            )
                        except TelegramAPIError as exc:
                            # Telegram's explicit 429 rejection is retryable. Other outcomes
                            # are ambiguous and this read-only result may safely be abandoned.
                            if exc.retry_after_seconds is not None:
                                raise
                            LOGGER.info("Telegram inline answer was unavailable")
                        if results:
                            metrics.record_reply()
                        else:
                            metrics.record_ignored_update()
                        offset = _advance_update_cursor(cursor, offset, update_id)
                        continue

                    callback_query = parsed_update.callback_query
                    if callback_query is not None:
                        try:
                            await api.answer_callback_query(
                                str(callback_query["id"]),
                                text="این دکمه در نسخهٔ فعلی پشتیبانی نمی‌شود.",
                            )
                        except TelegramAPIError as exc:
                            # A 429 is an explicit rejection and must retain normal
                            # backoff semantics. Other callback failures are non-replayable:
                            # callback tokens expire quickly and carry no state-changing action.
                            if exc.retry_after_seconds is not None:
                                raise
                            LOGGER.info("Telegram callback acknowledgement was unavailable")
                        metrics.record_ignored_update()
                        offset = _advance_update_cursor(cursor, offset, update_id)
                        continue

                    message = parsed_update.message
                    if message is None:
                        metrics.record_ignored_update()
                        offset = _advance_update_cursor(cursor, offset, update_id)
                        continue
                    chat = message["chat"]
                    chat_id = chat["id"]
                    if isinstance(chat_id, bool) or not isinstance(chat_id, int):
                        metrics.record_ignored_update()
                        offset = _advance_update_cursor(cursor, offset, update_id)
                        continue

                    caption = message.get("caption")
                    if has_openmontage_import_command(caption):
                        sender = message.get("from") or {}
                        sender_id = sender.get("id") if isinstance(sender, dict) else None
                        if (
                            chat.get("type") != "private"
                            or isinstance(sender_id, bool)
                            or not isinstance(sender_id, int)
                            or sender_id != chat_id
                            or not access.is_owner(sender_id)
                        ):
                            metrics.record_ignored_update()
                        else:
                            try:
                                draft_id = parse_openmontage_import_caption(caption)
                                if hub is None:
                                    response = "اتصال امن HUB در دسترس نیست؛ فایل وارد نشد."
                                else:
                                    imported = await import_openmontage_document(
                                        api,
                                        hub,
                                        telegram_user_id=sender_id,
                                        draft_id=draft_id,
                                        update_id=update_id,
                                        document=message.get("document"),
                                    )
                                    response = format_openmontage_import_response(imported)
                            except OpenMontageImportError as exc:
                                if "20 MB" in str(exc):
                                    response = "حجم فایل از سقف ۲۰ مگابایت بیشتر است یا اندازهٔ فایل معتبر نیست."
                                elif "Document" in str(exc):
                                    response = "فایل را در تلگرام به‌صورت Document ارسال کن، نه Photo یا پیام متنی."
                                else:
                                    response = "فرمت فایل یا دستور معتبر نیست. روش استفاده: /openmontageimport CONTENT_DRAFT_ID"
                            except HubClientError as exc:
                                if exc.status_code == 403:
                                    response = "مجوز video:write برای این اتصال فعال نیست؛ مالک باید آن را جداگانه در پنل HUB اعطا کند."
                                elif exc.status_code == 404:
                                    response = "Draft ویدیویی پیدا نشد یا متعلق به حساب متصل نیست."
                                elif exc.status_code == 409:
                                    response = "این درخواست با تعارض وضعیت یا اجرای قبلی مواجه شده است؛ پیش از ارسال مجدد، وضعیت Draft را در HUB بررسی کن."
                                elif exc.status_code == 413:
                                    response = "فایل از سقف مجاز ۲۰ مگابایت بیشتر است."
                                elif exc.status_code == 415:
                                    response = "فایل MP4 معتبر نیست؛ فایل را دوباره به‌صورت Document بفرست."
                                elif exc.status_code == 422:
                                    response = "این Draft تلگرامی از نوع قابل‌اتصال پشتیبانی نمی‌کند."
                                elif exc.status_code == 429:
                                    response = "ظرفیت دریافت رسانه موقتاً مشغول است؛ درخواست جدیدی بفرست."
                                else:
                                    response = "اتصال فایل به HUB کامل نشد؛ وضعیت Draft تغییر موفقیت‌آمیز گزارش نشد."
                            except (TelegramAPIError, ValueError):
                                response = "دریافت فایل از تلگرام کامل نشد یا فایل MP4 معتبر نبود؛ تغییری در Draft تأیید نشده است."
                            await _send_response(api, chat_id, response)
                            metrics.record_reply()
                        offset = _advance_update_cursor(cursor, offset, update_id)
                        continue

                    if any(field in message for field in ("document", "photo", "audio", "voice")):
                        if isinstance(caption, str) and caption.strip().lower().startswith("/shelf"):
                            try:
                                parsed_shelf_save = parse_shelf_save_caption(caption)
                            except ValueError as exc:
                                await _send_response(api, chat_id, str(exc))
                                metrics.record_reply()
                                offset = _advance_update_cursor(cursor, offset, update_id)
                                continue

                            sender = message.get("from") or {}
                            sender_id = sender.get("id") if isinstance(sender, dict) else None
                            if (
                                parsed_shelf_save is None
                                or chat.get("type") != "private"
                                or isinstance(sender_id, bool)
                                or not isinstance(sender_id, int)
                                or sender_id != chat_id
                                or not access.is_owner(sender_id)
                            ):
                                metrics.record_ignored_update()
                                offset = _advance_update_cursor(cursor, offset, update_id)
                                continue
                            if file_shelf is None:
                                await _send_response(api, chat_id, "کتابخانه فایل به‌دلیل در دسترس نبودن کلید امن سیستم‌عامل غیرفعال است.")
                                metrics.record_reply()
                                offset = _advance_update_cursor(cursor, offset, update_id)
                                continue

                            document = message.get("document")
                            if not isinstance(document, dict):
                                response = "برای ذخیره، فایل را به‌صورت Document بفرست؛ Photo یا Voice پذیرفته نمی‌شود."
                            else:
                                file_id = document.get("file_id")
                                file_size = document.get("file_size")
                                if (
                                    not isinstance(file_id, str)
                                    or not file_id
                                    or file_id != file_id.strip()
                                    or any(ch.isspace() for ch in file_id)
                                    or (file_size is not None and (
                                        isinstance(file_size, bool)
                                        or not isinstance(file_size, int)
                                        or file_size < 0
                                        or file_size > MAX_FILE_BYTES
                                    ))
                                ):
                                    response = "شناسه یا اندازه فایل معتبر نیست؛ سقف هر فایل ۲۰ مگابایت است."
                                else:
                                    try:
                                        payload = await api.download_file(file_id, max_bytes=MAX_FILE_BYTES)
                                        tags, title = parsed_shelf_save
                                        item, created = file_shelf.save(
                                            sender_id,
                                            payload,
                                            filename=document.get("file_name") or "file",
                                            title=title,
                                            tags=tags,
                                        )
                                        response = (
                                            ("فایل رمزگذاری و ذخیره شد." if created else "این فایل قبلاً ذخیره شده بود؛ نسخه تکراری ساخته نشد.")
                                            + "\nعنوان: " + item.title
                                            + "\nشناسه: " + item.file_id
                                            + "\nنوع: " + item.kind
                                            + f"\nحجم: {item.size_bytes / 1_000_000:.2f} MB"
                                        )
                                    except FileShelfError:
                                        response = "ذخیره فایل انجام نشد؛ نوع فایل پشتیبانی نمی‌شود، محدودیت ظرفیت رد شده یا کلید رمزگذاری در دسترس نیست."
                                    except TelegramAPIError:
                                        response = "دریافت فایل از تلگرام ناموفق بود؛ فایل ذخیره نشد."
                            await _send_response(api, chat_id, response)
                            metrics.record_reply()
                            offset = _advance_update_cursor(cursor, offset, update_id)
                            continue

                    if any(field in message for field in ("document", "photo", "audio", "voice")):
                        if not router.allow_media(message):
                            metrics.record_ignored_update()
                            offset = _advance_update_cursor(cursor, offset, update_id)
                            continue
                        media_outcome = await process_telegram_attachment(
                            api,
                            delivery_store,
                            update_id=update_id,
                            chat_id=chat_id,
                            message=message,
                            hrtf_sofa_path=settings.hrtf_sofa_path,
                            is_owner=router.is_owner_message(message),
                        )
                        if media_outcome == "quarantined":
                            LOGGER.warning(
                                "Telegram attachment delivery was quarantined; no automatic resend; update=%s",
                                update_id,
                            )
                        else:
                            metrics.record_reply()
                        offset = _advance_update_cursor(cursor, offset, update_id)
                        continue

                    response = router.route(message)
                    if response is None:
                        metrics.record_ignored_update()
                        offset = _advance_update_cursor(cursor, offset, update_id)
                        continue

                    sender = message.get("from") or {}
                    user_id = sender.get("id") if isinstance(sender.get("id"), int) else None
                    if user_id is not None:
                        try:
                            gamification_store.record_activity(user_id, update_id)
                        except (GamificationError, ValueError):
                            LOGGER.warning("Gamification activity could not be recorded")
                    text = message.get("text", "")
                    normalized_text = text.strip() if isinstance(text, str) else ""
                    command_name = (
                        normalized_text.split(maxsplit=1)[0].split("@", 1)[0].lower()
                        if normalized_text else ""
                    )
                    try:
                        analytics_store.record_event(category_for_command(command_name))
                    except (AnalyticsError, ValueError):
                        LOGGER.warning("Aggregate analytics could not be recorded")

                    if command_name in {"/profile", "/achievements", "/leaderboard"}:
                        if user_id is None:
                            response = "شناسه کاربر معتبر نیست."
                        else:
                            response = handle_gamification_command(
                                gamification_store,
                                user_id,
                                normalized_text,
                            ) or "فرمان بازی‌وارسازی شناخته نشد."
                    elif command_name == "/wordle":
                        if user_id is None:
                            response = "شناسه کاربر معتبر نیست."
                        else:
                            response = handle_wordle_command(
                                wordle_store,
                                user_id,
                                normalized_text,
                            )
                    elif command_name == "/trivia":
                        if user_id is None:
                            response = "شناسه کاربر معتبر نیست."
                        else:
                            response = handle_trivia_command(
                                trivia_store,
                                user_id,
                                normalized_text,
                            )
                    elif command_name == "/draw":
                        prompt = normalized_text.partition(" ")[2].strip()
                        if not prompt:
                            response = "روش استفاده: /draw توضیح تصویر موردنظر"
                        elif image_generator is None:
                            response = "تولید تصویر هنوز پیکربندی نشده است؛ سرویس فقط با کلید و مدل صریح فعال می‌شود."
                        else:
                            image_outcome = await generate_and_send_image(
                                image_generator,
                                api,
                                delivery_store,
                                update_id=update_id,
                                chat_id=chat_id,
                                prompt=prompt,
                            )
                            if image_outcome == "delivered":
                                metrics.record_reply()
                                offset = _advance_update_cursor(cursor, offset, update_id)
                                continue
                            if image_outcome == "already_delivered":
                                offset = _advance_update_cursor(cursor, offset, update_id)
                                continue
                            if image_outcome == "invalid_input":
                                response = "توضیح تصویر باید بین ۱ تا ۶۰۰ نویسه باشد."
                            else:
                                await _send_response(
                                    api,
                                    chat_id,
                                    "تولید یا ارسال تصویر با نتیجه قابل‌تأیید کامل نشد. برای جلوگیری از تولید یا ارسال تکراری، این درخواست خودکار تکرار نمی‌شود؛ یک دستور جدید بفرست.",
                                )
                                offset = _advance_update_cursor(cursor, offset, update_id)
                                continue
                    elif command_name == "/export":
                        if user_id is None or chat_id != user_id:
                            response = "برای حفظ حریم خصوصی، خروجی شخصی فقط در گفتگوی خصوصی خودت ارسال می‌شود."
                        else:
                            try:
                                exported = build_personal_export(
                                    user_id,
                                    bookmarks=bookmark_store,
                                    habits=habit_store,
                                    reminders=reminder_store,
                                    pomodoro=pomodoro_store,
                                    gamification=gamification_store,
                                    wordle=wordle_store,
                                )
                                export_delivery = await send_update_document(
                                    api,
                                    delivery_store,
                                    update_id=update_id,
                                    chat_id=chat_id,
                                    document=exported.encode("utf-8"),
                                    filename="mr-siavash-personal-export.json",
                                    caption=(
                                        "خروجی JSON نسخهٔ ۱؛ فقط داده‌های محلی این حساب. "
                                        "حافظه و وظایف Hub، تاریخچهٔ مکالمات و حساب‌های خارجی در آن نیستند."
                                    ),
                                )
                                if export_delivery == "quarantined":
                                    LOGGER.warning(
                                        "Personal JSON export delivery was quarantined; no automatic resend; update=%s",
                                        update_id,
                                    )
                                else:
                                    metrics.record_reply()
                                offset = _advance_update_cursor(cursor, offset, update_id)
                                continue
                            except (PersonalExportError, OSError, ValueError):
                                response = "ساخت خروجی شخصی کامل نشد؛ داده‌ای ارسال نشد."
                    elif command_name == "/irnid":
                        national_id = normalized_text.partition(" ")[2].strip()
                        if not national_id:
                            response = "روش استفاده: /irnid ۱۰ رقم کد ملی\nفقط قالب و رقم کنترلی بررسی می‌شود؛ هویت شخص استعلام نمی‌شود."
                        elif is_valid_iranian_national_id(national_id):
                            response = "قالب و رقم کنترلی کد ملی معتبر است؛ این نتیجه هویت یا مالکیت کد را تأیید نمی‌کند."
                        else:
                            response = "قالب یا رقم کنترلی کد ملی نامعتبر است."
                    elif user_id is not None and access.is_owner(user_id):
                        if command_name == "/shelf":
                            if chat_id != user_id or chat.get("type") != "private":
                                response = "کتابخانه فایل فقط در گفت‌وگوی خصوصی مالک قابل استفاده است."
                            elif file_shelf is None:
                                response = "کتابخانه فایل به‌دلیل در دسترس نبودن کلید امن سیستم‌عامل غیرفعال است."
                            else:
                                action, argument = parse_shelf_command(normalized_text)
                                try:
                                    if action == "list":
                                        response = format_file_shelf_entries(file_shelf.list_for_owner(user_id))
                                    elif action == "search":
                                        response = format_file_shelf_entries(file_shelf.search_for_owner(user_id, argument))
                                    elif action == "delete":
                                        response = "فایل از کتابخانه حذف شد." if file_shelf.delete_for_owner(user_id, argument) else "فایل پیدا نشد یا متعلق به این حساب نیست."
                                    elif action == "get":
                                        stored = file_shelf.read_for_owner(user_id, argument)
                                        if stored is None:
                                            response = "فایل پیدا نشد یا متعلق به این حساب نیست."
                                        else:
                                            payload, item = stored
                                            delivery = await send_update_document(
                                                api,
                                                delivery_store,
                                                update_id=update_id,
                                                chat_id=chat_id,
                                                document=payload,
                                                filename=item.output_filename,
                                                caption="دریافت از کتابخانه خصوصی فایل · " + item.title,
                                            )
                                            if delivery == "quarantined":
                                                LOGGER.warning("File shelf delivery was quarantined; no automatic resend; update=%s", update_id)
                                            else:
                                                metrics.record_reply()
                                            offset = _advance_update_cursor(cursor, offset, update_id)
                                            continue
                                    else:
                                        response = (
                                            "کتابخانه فایل خصوصی و رمزگذاری‌شده\n"
                                            "/shelf — فهرست فایل‌ها\n"
                                            "/shelf search QUERY — جست‌وجو در عنوان، نام و برچسب\n"
                                            "/shelf get FILE_ID — دریافت فایل\n"
                                            "/shelf delete FILE_ID — حذف فایل\n"
                                            "برای ذخیره، یک Document را با کپشن /shelf save tag1,tag2 | title ارسال کن."
                                        )
                                except (FileShelfError, ValueError):
                                    response = "عملیات کتابخانه فایل کامل نشد؛ شناسه، جست‌وجو یا وضعیت ذخیره‌سازی را بررسی کن."
                        elif command_name == "/health":
                            response = _runtime_health_response(metrics)
                        elif command_name == "/analytics":
                            response = analytics_store.format_summary(days=30)
                        elif command_name in OWNER_HUB_COMMANDS:
                            command_response = await _owner_hub_command(
                                text,
                                telegram_user_id=user_id,
                                update_id=update_id if isinstance(update_id, int) else 0,
                                hub=hub,
                                settings=settings,
                                task_watches=task_watches,
                                task_plans=task_plans,
                                api=api,
                                chat_id=chat_id,
                            )
                            if command_response is not None:
                                response = command_response
                        elif command_name == "/pomodoro":
                            response = handle_pomodoro_command(
                                pomodoro_store,
                                user_id,
                                text,
                            )
                        elif command_name == "/bookmark":
                            response = handle_bookmark_command(
                                bookmark_store,
                                user_id,
                                text,
                            )
                        elif command_name == "/habit":
                            response = handle_habit_command(
                                habit_store,
                                user_id,
                                text,
                            )
                        elif command_name == "/preferences":
                            if user_id is None or not access.is_owner(user_id):
                                response = "تنظیمات شخصی فقط برای مالک ربات فعال است."
                            else:
                                response = handle_preferences_command(
                                    personal_profile_store,
                                    habit_store,
                                    user_id,
                                    normalized_text,
                                )
                        elif command_name == "/session":
                            if user_id is None:
                                response = "شناسه کاربر معتبر نیست."
                            else:
                                response = _owner_session_command(
                                    conversation_store,
                                    access,
                                    user_id,
                                    normalized_text,
                                )
                        elif command_name in {"/remind", "/reminders"}:
                            response = handle_reminder_command(
                                reminder_store,
                                user_id,
                                text,
                                habit_store.timezone_for_user(user_id),
                            )
                        elif command_name == "/site":
                            query = normalized_text.partition(" ")[2].strip()
                            if not query:
                                response = "روش استفاده: /site پرسش عمومی درباره سایت"
                            else:
                                try:
                                    result = await site.ask(query)
                                    response = site.format_answer(result)
                                    if user_id is not None:
                                        _record_site_exchange(
                                            conversation_store,
                                            access,
                                            telegram_user_id=user_id,
                                            update_id=update_id,
                                            user_text=query,
                                            assistant_text=response,
                                        )
                                except ValueError:
                                    response = "پرسش عمومی باید بین ۱ تا ۱۲۰۰ نویسه باشد."
                                except SiteGatewayError:
                                    response = "درگاه عمومی سایت فعلاً در دسترس نیست؛ کمی بعد دوباره تلاش کن."
                    elif (
                        user_id is not None
                        and not access.is_owner(user_id)
                        and settings.public_enabled
                        and normalized_text
                        and not normalized_text.startswith("/")
                    ):
                        try:
                            result = await site.ask(normalized_text)
                            response = site.format_answer(result)
                        except ValueError:
                            response = "پرسش عمومی باید بین ۱ تا ۱۲۰۰ نویسه باشد."
                        except SiteGatewayError:
                            response = "دستیار عمومی سایت فعلاً در دسترس نیست؛ کمی بعد دوباره تلاش کن."
                    if command_name in {"/poll", "/quiz"}:
                        try:
                            poll_spec = parse_poll_command(normalized_text)
                        except ValueError as exc:
                            response = str(exc)
                        else:
                            poll_outcome = await send_update_poll(
                                api,
                                delivery_store,
                                update_id=update_id,
                                chat_id=chat_id,
                                spec=poll_spec,
                            )
                            if poll_outcome == "quarantined":
                                LOGGER.warning(
                                    "Telegram poll delivery was quarantined; no automatic resend; update=%s",
                                    update_id,
                                )
                            else:
                                metrics.record_reply()
                            offset = _advance_update_cursor(cursor, offset, update_id)
                            continue

                    delivery_outcome = await send_update_response(
                        api,
                        delivery_store,
                        update_id=update_id,
                        chat_id=chat_id,
                        response=response,
                    )
                    if delivery_outcome == "quarantined":
                        LOGGER.warning(
                            "Telegram reply delivery was quarantined; no automatic resend; update=%s",
                            update_id,
                        )
                    else:
                        metrics.record_reply()
                    offset = _advance_update_cursor(cursor, offset, update_id)
                if (
                    hub is not None
                    and settings.hub_integration_enabled
                    and time.monotonic() - last_task_watch_poll >= 30
                ):
                    await _poll_task_watches(api, hub, task_watches)
                    try:
                        events = await advance_ready_plan_steps(
                            hub, task_plans, task_watches, settings.owner_ids
                        )
                    except Exception:  # noqa: BLE001 - plan advancement must not stop Telegram polling
                        LOGGER.exception("Dependency-aware task-plan advancement failed")
                        events = ()
                    for event in events:
                        if event.kind == "submitted" and event.task_id:
                            message = (
                                f"پیش‌نیازهای مرحله {event.step_index + 1} طرح {event.plan_id} کامل شد؛ "
                                f"وظیفه به Hub ارسال شد.\nشناسه: {event.task_id}\n"
                                f"پیگیری: /taskprogress {event.task_id}"
                            )
                        else:
                            reason = {
                                "dependency_failed": "یکی از پیش‌نیازها ناموفق یا لغوشده است",
                                "dependency_blocked": "یکی از پیش‌نیازهای قبلی مسدود شده است",
                                "hub_policy_denied": "Hub به دلیل مجوز یا سیاست اجرا، ثبت مرحله را رد کرد",
                            }.get(event.reason or "", "پیش‌نیازها کامل نشدند")
                            message = (
                                f"مرحله {event.step_index + 1} طرح {event.plan_id} مسدود شد: {reason}.\n"
                                f"وضعیت کامل: /taskplanstatus {event.plan_id}"
                            )
                        try:
                            await _send_response(api, event.telegram_user_id, message)
                        except TelegramAPIError:
                            LOGGER.warning("Task-plan advancement notification failed or has unknown outcome")
                    last_task_watch_poll = time.monotonic()
                metrics.emit(LOGGER)
            except TelegramAPIError as exc:
                metrics.record_telegram_api_error()
                metrics.emit(LOGGER)
                retry_delay = _telegram_retry_delay(exc, backoff)
                LOGGER.warning(
                    "Telegram polling request failed; retrying after %d seconds",
                    retry_delay,
                )
                try:
                    await asyncio.wait_for(stop.wait(), timeout=retry_delay)
                except TimeoutError:
                    pass
                backoff = min(backoff * 2, 30)
    finally:
        stop.set()
        pomodoro_scheduler.cancel()
        reminder_scheduler.cancel()
        await asyncio.gather(
            pomodoro_scheduler,
            reminder_scheduler,
            return_exceptions=True,
        )
        if hub is not None:
            await hub.close()
        await site.close()
        if image_generator is not None:
            await image_generator.close()
        await api.close()
        metrics.emit(LOGGER)
        LOGGER.info("Telegram polling stopped")


def _agent_token_command(action: str) -> None:
    """Manage the EL_AGENT token locally without echoing or persisting plaintext."""
    from getpass import getpass

    from el_ai.integrations.local_agent import (
        LocalAgentError,
        delete_local_agent_token,
        local_agent_token_is_configured,
        store_local_agent_token,
    )

    if action == "set":
        token = getpass("EL_AGENT API token (input hidden): ")
        confirmation = getpass("Repeat EL_AGENT API token: ")
        if not token or token != confirmation:
            raise SystemExit("Token entry did not match; nothing was saved.")
        try:
            store_local_agent_token(token)
        except LocalAgentError as exc:
            raise SystemExit(str(exc)) from None
        print("EL_AGENT token stored and verified in the Windows credential vault.")
        return
    if action == "status":
        try:
            configured = local_agent_token_is_configured()
        except LocalAgentError as exc:
            raise SystemExit(str(exc)) from None
        print("EL_AGENT token: configured" if configured else "EL_AGENT token: not configured")
        return
    if action == "delete":
        try:
            deleted = delete_local_agent_token()
        except LocalAgentError as exc:
            raise SystemExit(str(exc)) from None
        print("EL_AGENT token removed." if deleted else "No EL_AGENT token was stored.")
        return
    raise SystemExit("Use: el-ai agent-token {set|status|delete}")


def main() -> None:
    # Explicit shell/OS environment variables take precedence over local .env values.
    load_dotenv(override=False)
    parser = argparse.ArgumentParser(prog="el-ai")
    parser.add_argument(
        "command",
        nargs="?",
        choices=("run", "doctor", "agent-token", "client-id"),
        default="run",
    )
    parser.add_argument(
        "agent_token_action",
        nargs="?",
        choices=("set", "status", "delete"),
    )
    parser.add_argument("--json", action="store_true", dest="json_output")
    args = parser.parse_args()
    if args.command == "doctor":
        if args.agent_token_action is not None:
            parser.error("doctor does not accept a second positional argument")
        from el_ai.doctor import main as doctor_main

        raise SystemExit(doctor_main(json_output=args.json_output))
    if args.command == "agent-token":
        if args.agent_token_action is None:
            parser.error("agent-token requires set, status, or delete")
        if args.json_output:
            parser.error("--json is only supported with the doctor command")
        _agent_token_command(args.agent_token_action)
        return
    if args.command == "client-id":
        if args.agent_token_action is not None or args.json_output:
            parser.error("client-id does not accept additional arguments")
        try:
            client_id = load_or_create_client_id(
                Path(os.getenv("EL_AI_STATE_DIR", "./data")).expanduser()
            )
        except InstanceIdentityError as exc:
            raise SystemExit("EL_AI client identity is unavailable") from exc
        print(f"EL_AI client ID: {client_id}")
        return
    if args.agent_token_action is not None:
        parser.error("run does not accept a second positional argument")
    if args.json_output:
        parser.error("--json is only supported with the doctor command")

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )
    try:
        settings = Settings.from_env()
    except ConfigurationError as exc:
        raise SystemExit(f"Configuration error: {exc}") from exc
    asyncio.run(run(settings))


if __name__ == "__main__":
    main()
