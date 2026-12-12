import asyncio
import json
import pytest
import time

from el_ai.config import Settings
from el_ai.telegram.business_connections import BusinessConnectionStore
from el_ai.telegram.business_processor import BusinessEventProcessor
from el_ai.telegram.updates import parse_telegram_update
from el_ai.integrations.hub import HubClientError
from el_ai.integrations.secrets import SecretStoreError
from el_ai.main import (
    main,
    BRIDGE_OWNER_COMMANDS,
    BRIDGE_AGENT_COMMANDS,
    _build_hub_client,
    _bridge_job_command,
    _bridge_update_id,
    _format_result,
    _owner_hub_command,
    _run_cloudflare_bridge,
    _runtime_health_response,
    _register_command_menu,
    run,
    OWNER_HUB_COMMANDS,
    OWNER_BOT_COMMANDS,
    PUBLIC_BOT_COMMANDS,
    _poll_task_watches,
    _run_pomodoro_scheduler,
    _run_reminder_scheduler,
    _process_business_update,
    _send_response,
    _telegram_retry_delay,
    _owner_session_command,
    _record_site_exchange,
)
from el_ai.observability import RuntimeMetrics
from el_ai.telegram.task_watch import TaskWatchStore
from el_ai.telegram.task_plan import TaskPlanStore
from el_ai.telegram.bridge import BridgeJob
from el_ai.telegram.api import TelegramAPIError
from el_ai.telegram.delivery import DeliveryStore
from el_ai.telegram.pomodoro import PomodoroStore
from el_ai.telegram.reminders import ReminderStore
from el_ai.telegram.access import AccessController
from el_ai.telegram.conversations import ConversationStore as BaseConversationStore

class _StaticConversationKeyProvider:
    def __init__(self):
        self.key = b"conversation-test-key-32-bytes!!"

    def get_existing_key(self):
        return self.key

    def get_or_create_key(self):
        return self.key


def _conversation_store(path):
    return BaseConversationStore(path, key_provider=_StaticConversationKeyProvider())

def _settings(
    *,
    enabled: bool,
    allow_render_private_network: bool = False,
) -> Settings:
    return Settings(
        telegram_bot_token="test-token",
        owner_ids=frozenset({123}),
        hub_api_base_url="http://127.0.0.1:8000",
        hub_integration_enabled=enabled,
        hub_allow_render_private_network=allow_render_private_network,
    )


def test_disabled_hub_integration_does_not_initialize_keyring(monkeypatch):
    def unexpected_keyring_initialization():
        raise AssertionError("Keyring must not be accessed while Hub integration is disabled")

    monkeypatch.setattr("el_ai.main.KeyringCredentialStore", unexpected_keyring_initialization)
    assert _build_hub_client(_settings(enabled=False), "client-id") is None


def test_enabled_hub_integration_initializes_the_scoped_client(monkeypatch):
    marker = object()
    store = object()
    monkeypatch.setattr("el_ai.main.KeyringCredentialStore", lambda: store)

    def build_client(
        base_url,
        client_id,
        credential_store,
        *,
        allow_remote,
        allow_render_private_network,
    ):
        assert base_url == "http://127.0.0.1:8000"
        assert client_id == "client-id"
        assert credential_store is store
        assert allow_remote is False
        assert allow_render_private_network is False
        return marker

    monkeypatch.setattr("el_ai.main.HubClient", build_client)
    assert _build_hub_client(_settings(enabled=True), "client-id") is marker


def test_enabled_hub_client_forwards_explicit_render_private_network_opt_in(monkeypatch):
    marker = object()
    store = object()
    monkeypatch.setattr("el_ai.main.KeyringCredentialStore", lambda: store)

    def build_client(
        base_url,
        client_id,
        credential_store,
        *,
        allow_remote,
        allow_render_private_network,
    ):
        assert base_url == "http://mr-siavash-hub-ai:10000"
        assert client_id == "client-id"
        assert credential_store is store
        assert allow_remote is False
        assert allow_render_private_network is True
        return marker

    monkeypatch.setattr("el_ai.main.HubClient", build_client)
    settings = Settings(
        telegram_bot_token=None,
        owner_ids=frozenset({123}),
        hub_api_base_url="http://mr-siavash-hub-ai:10000",
        hub_integration_enabled=True,
        hub_allow_render_private_network=True,
    )

    assert _build_hub_client(settings, "client-id") is marker


def test_unavailable_keyring_fails_closed(monkeypatch):
    def unavailable():
        raise SecretStoreError("test-only failure")

    monkeypatch.setattr("el_ai.main.KeyringCredentialStore", unavailable)
    with pytest.raises(SecretStoreError):
        _build_hub_client(_settings(enabled=True), "client-id")


def test_pair_command_cannot_bypass_explicit_hub_opt_in():
    class UnexpectedHub:
        async def pair(self, *_args):
            raise AssertionError("Pairing must not run while Hub integration is disabled")

    result = asyncio.run(_owner_hub_command(
        "/pair test-only-code", telegram_user_id=123, update_id=1,
        hub=UnexpectedHub(), settings=_settings(enabled=False)))
    assert result is not None
    assert "غیرفعال" in result


def test_send_response_delivers_every_chunk_without_truncation():
    class FakeAPI:
        def __init__(self):
            self.sent = []

        async def send_message(self, chat_id, text):
            self.sent.append((chat_id, text))

    api = FakeAPI()
    response = "پاسخ طولانی ✨ 😀 " * 1200

    asyncio.run(_send_response(api, 123, response))

    assert len(api.sent) > 1
    assert all(chat_id == 123 for chat_id, _ in api.sent)
    assert "".join(text for _, text in api.sent) == response
    assert all(len(text.encode("utf-16-le")) // 2 <= 4096 for _, text in api.sent)


def test_format_result_preserves_complete_large_hub_payload():
    payload = {"items": [{"text": "😀" * 2000}]}

    rendered = _format_result(payload)

    assert json.loads(rendered) == payload


def test_pairinfo_reports_the_same_stable_client_identity_used_by_the_bridge(monkeypatch):
    client_id = "00000000-0000-4000-8000-000000000001"
    settings = _settings(enabled=False)
    observed_state_dirs = []
    monkeypatch.setattr(
        "el_ai.main.load_or_create_client_id",
        lambda state_dir: observed_state_dirs.append(state_dir) or client_id,
    )

    result = asyncio.run(_owner_hub_command(
        "/pairinfo",
        telegram_user_id=123,
        update_id=1,
        hub=None,
        settings=settings,
    ))

    assert result.splitlines() == [
        "اطلاعات جفت‌سازی امن EL_AI با HUB",
        "Telegram ID: 123",
        f"Client ID: {client_id}",
        "کد یک‌بارمصرف را فقط برای همین Telegram ID و Client ID در پنل HUB بساز.",
    ]
    assert observed_state_dirs == [settings.state_dir]
    assert "/pairinfo" in OWNER_HUB_COMMANDS
    assert "/pairinfo" in BRIDGE_OWNER_COMMANDS


def test_pair_command_uses_real_line_breaks():
    class FakeHub:
        async def pair(self, code, telegram_user_id):
            assert code == "test-only-code"
            assert telegram_user_id == 123
            return {"client_id": "client-123", "scopes": ["tasks.read", "memory.read"]}

    result = asyncio.run(_owner_hub_command(
        "/pair test-only-code",
        telegram_user_id=123,
        update_id=2,
        hub=FakeHub(),
        settings=_settings(enabled=True),
    ))

    assert result.splitlines() == [
        "اتصال امن با Hub برقرار شد.",
        "Client ID: client-123",
        "Scopes: tasks.read, memory.read",
    ]


def test_task_status_command_fetches_only_a_valid_task_identifier():
    task_id = "12345678-1234-4234-8234-123456789abc"

    class FakeHub:
        async def get_task(self, telegram_user_id, requested_id):
            assert telegram_user_id == 123
            assert requested_id == task_id
            return {"task_id": task_id, "status": "succeeded"}

    rendered = asyncio.run(_owner_hub_command(
        f"/taskstatus {task_id}",
        telegram_user_id=123,
        update_id=3,
        hub=FakeHub(),
        settings=_settings(enabled=True),
    ))
    assert json.loads(rendered) == {"task_id": task_id, "status": "succeeded"}

    invalid = asyncio.run(_owner_hub_command(
        "/taskstatus not-a-uuid",
        telegram_user_id=123,
        update_id=4,
        hub=FakeHub(),
        settings=_settings(enabled=True),
    ))
    assert "UUID" in invalid


def test_tasks_command_uses_cursor_and_returns_a_clear_next_page_command():
    class FakeHub:
        async def list_tasks(self, telegram_user_id, *, cursor=None, limit=20, status=None):
            assert telegram_user_id == 123
            assert cursor == "cursor-current"
            assert limit == 20
            assert status is None
            return {
                "tasks": [{"task_id": "task-1"}],
                "count": 1,
                "has_more": True,
                "next_cursor": "cursor-next",
            }

    rendered = asyncio.run(_owner_hub_command(
        "/tasks cursor-current",
        telegram_user_id=123,
        update_id=5,
        hub=FakeHub(),
        settings=_settings(enabled=True),
    ))
    payload, next_page = rendered.split("\n\nصفحه بعد: ", 1)
    assert json.loads(payload) == {
        "tasks": [{"task_id": "task-1"}],
        "count": 1,
        "has_more": True,
    }
    assert next_page == "/tasks cursor-next"


def test_tasks_command_handles_invalid_cursor_without_crashing():
    class FakeHub:
        async def list_tasks(self, *_args, **_kwargs):
            raise ValueError("invalid cursor")

    rendered = asyncio.run(_owner_hub_command(
        "/tasks invalid",
        telegram_user_id=123,
        update_id=6,
        hub=FakeHub(),
        settings=_settings(enabled=True),
    ))
    assert "نشانگر صفحه" in rendered


def test_runtime_health_response_contains_only_aggregate_polling_state():
    metrics = RuntimeMetrics()
    metrics.record_poll(3)
    metrics.record_reply()

    payload = json.loads(_runtime_health_response(metrics))

    assert payload["polling_status"] == "healthy"
    assert payload["polls"] == 1
    assert payload["updates_received"] == 3
    assert payload["replies_sent"] == 1
    assert not {"message", "chat_id", "user_id", "update_id", "access_token"} & payload.keys()



def test_task_result_command_returns_terminal_result_and_handles_pending_state():
    task_id = "12345678-1234-4234-8234-123456789abc"

    class FakeHub:
        async def get_task_result(self, telegram_user_id, requested_id):
            assert telegram_user_id == 123
            assert requested_id == task_id
            return {"result": {"message": "done"}}

    rendered = asyncio.run(_owner_hub_command(
        f"/taskresult {task_id}",
        telegram_user_id=123,
        update_id=30,
        hub=FakeHub(),
        settings=_settings(enabled=True),
    ))
    assert json.loads(rendered) == {"result": {"message": "done"}}

    class PendingHub:
        async def get_task_result(self, *_args):
            from el_ai.integrations.hub import HubClientError
            raise HubClientError("not ready", status_code=409)

    pending = asyncio.run(_owner_hub_command(
        f"/taskresult {task_id}",
        telegram_user_id=123,
        update_id=31,
        hub=PendingHub(),
        settings=_settings(enabled=True),
    ))
    assert "هنوز آماده نیست" in pending


def test_task_cancel_command_uses_valid_uuid_and_explains_pending_only_policy():
    task_id = "12345678-1234-4234-8234-123456789abc"

    class FakeHub:
        async def cancel_task(self, telegram_user_id, requested_id):
            assert telegram_user_id == 123
            assert requested_id == task_id
            return {"task_id": task_id, "status": "cancelled"}

    rendered = asyncio.run(_owner_hub_command(
        f"/taskcancel {task_id}",
        telegram_user_id=123,
        update_id=32,
        hub=FakeHub(),
        settings=_settings(enabled=True),
    ))
    assert json.loads(rendered)["status"] == "cancelled"

    class RunningHub:
        async def cancel_task(self, *_args):
            raise HubClientError("not cancellable", status_code=409)

    blocked = asyncio.run(_owner_hub_command(
        f"/taskcancel {task_id}",
        telegram_user_id=123,
        update_id=33,
        hub=RunningHub(),
        settings=_settings(enabled=True),
    ))
    assert "فقط وظایف در صف" in blocked

    invalid = asyncio.run(_owner_hub_command(
        "/taskcancel not-a-uuid",
        telegram_user_id=123,
        update_id=34,
        hub=FakeHub(),
        settings=_settings(enabled=True),
    ))
    assert "UUID" in invalid


def test_tasks_command_filters_by_status_and_keeps_filter_in_next_page():
    class FakeHub:
        async def list_tasks(self, telegram_user_id, *, cursor=None, limit=20, status=None):
            assert telegram_user_id == 123
            assert cursor == "cursor-current"
            assert limit == 20
            assert status == "queued"
            return {
                "tasks": [{"task_id": "queued-task", "status": "queued"}],
                "count": 1,
                "has_more": True,
                "next_cursor": "cursor-next",
            }

    rendered = asyncio.run(_owner_hub_command(
        "/tasks queued cursor-current",
        telegram_user_id=123,
        update_id=35,
        hub=FakeHub(),
        settings=_settings(enabled=True),
    ))
    payload, next_page = rendered.split("\n\nصفحه بعد: ", 1)
    assert json.loads(payload)["tasks"][0]["status"] == "queued"
    assert next_page == "/tasks queued cursor-next"


def test_task_history_command_uses_a_valid_uuid_and_returns_events():
    task_id = "12345678-1234-4234-8234-123456789abc"

    class FakeHub:
        async def get_task_history(self, telegram_user_id, requested_id, *, limit=20, cursor=None):
            assert telegram_user_id == 123
            assert requested_id == task_id
            assert limit == 20
            assert cursor == "cursor-current"
            return {
                "task_id": task_id,
                "events": [{"event_type": "task.submitted", "outcome": "queued"}],
                "count": 1,
                "has_more": True,
                "next_cursor": "cursor-next",
            }

    rendered = asyncio.run(_owner_hub_command(
        f"/taskhistory {task_id} cursor-current",
        telegram_user_id=123,
        update_id=36,
        hub=FakeHub(),
        settings=_settings(enabled=True),
    ))
    payload, next_page = rendered.split("\n\nصفحه بعد: ", 1)
    assert json.loads(payload)["events"][0]["event_type"] == "task.submitted"
    assert next_page == f"/taskhistory {task_id} cursor-next"

    invalid = asyncio.run(_owner_hub_command(
        "/taskhistory not-a-uuid",
        telegram_user_id=123,
        update_id=37,
        hub=FakeHub(),
        settings=_settings(enabled=True),
    ))
    assert "UUID" in invalid


def test_tools_command_displays_only_catalog_metadata_and_never_executes_tools():
    class FakeHub:
        async def list_tools(self, telegram_user_id):
            assert telegram_user_id == 123
            return {
                "contract_version": "telegram_tool_catalog.v1",
                "execution_authorized": False,
                "count": 1,
                "tools": [
                    {
                        "name": "text.echo",
                        "description": "Echo input without external effects.",
                        "risk_class": "low",
                        "required_permissions": [],
                        "external_side_effect": False,
                        "replay_safety": "retry_safe",
                    }
                ],
            }

    rendered = asyncio.run(_owner_hub_command(
        "/tools", telegram_user_id=123, update_id=901,
        hub=FakeHub(), settings=_settings(enabled=True)
    ))
    assert "text.echo" in rendered
    assert "ریسک: low" in rendered
    assert "هیچ ابزاری با این دستور اجرا نمی‌شود" in rendered
    assert "اجرای ابزار، مجوزها و تأییدهای لازم مسیر جداگانه دارند" in rendered


def test_tools_command_explains_missing_read_scope():
    class FakeHub:
        async def list_tools(self, *_args):
            raise HubClientError("scope denied", status_code=403)

    rendered = asyncio.run(_owner_hub_command(
        "/tools", telegram_user_id=123, update_id=902,
        hub=FakeHub(), settings=_settings(enabled=True)
    ))
    assert "tools:read" in rendered


def test_tools_command_rejects_arguments_and_is_owner_bridge_allowlisted():
    class FakeHub:
        async def list_tools(self, *_args):
            raise AssertionError("Tool catalog must not be called with arguments")

    rendered = asyncio.run(_owner_hub_command(
        "/tools unexpected", telegram_user_id=123, update_id=903,
        hub=FakeHub(), settings=_settings(enabled=True)
    ))
    assert "/tools" in rendered
    assert "/tools" in OWNER_HUB_COMMANDS
    assert "/tools" in BRIDGE_OWNER_COMMANDS
    assert any(item["command"] == "tools" for item in OWNER_BOT_COMMANDS)


def test_owner_hub_dispatch_allowlist_covers_all_implemented_task_commands():
    assert {"/tasks", "/taskstatus", "/taskhistory", "/taskresult", "/taskcancel", "/memoryentry", "/memoryapprove", "/note", "/notes"} <= OWNER_HUB_COMMANDS
    assert {"/note", "/notes"} <= BRIDGE_OWNER_COMMANDS



def test_main_dispatches_read_only_doctor_without_loading_runtime_settings(monkeypatch):
    import sys

    import pytest

    from el_ai import doctor

    calls = []
    monkeypatch.setattr(sys, "argv", ["el-ai", "doctor", "--json"])
    monkeypatch.setattr(doctor, "main", lambda *, json_output=False: calls.append(json_output) or 0)

    with pytest.raises(SystemExit) as exc:
        main()

    assert exc.value.code == 0
    assert calls == [True]


def test_video_provider_command_reports_catalog_without_claiming_generation_started():
    class FakeHub:
        async def list_video_providers(self, telegram_user_id):
            assert telegram_user_id == 123
            return {
                "providers": [],
                "count": 0,
                "generation_available": False,
                "reason_code": "provider_unavailable",
                "execution": "not_started",
            }

    rendered = asyncio.run(_owner_hub_command(
        "/videoproviders", telegram_user_id=123, update_id=70,
        hub=FakeHub(), settings=_settings(enabled=True)
    ))
    payload = json.loads(rendered)
    assert payload["generation_available"] is False
    assert payload["execution"] == "not_started"


def test_video_history_command_preserves_cursor_and_hides_internal_cursor_payload():
    class FakeHub:
        async def list_video_generations(self, telegram_user_id, *, cursor=None, limit=10):
            assert telegram_user_id == 123
            assert cursor == "cursor-current"
            assert limit == 10
            return {
                "items": [{"generation_id": "generation-1", "status": "queued"}],
                "count": 1,
                "has_more": True,
                "next_cursor": "cursor-next",
            }

    rendered = asyncio.run(_owner_hub_command(
        "/videohistory cursor-current", telegram_user_id=123, update_id=71,
        hub=FakeHub(), settings=_settings(enabled=True)
    ))
    payload, next_page = rendered.split("\n\nصفحه بعد: ", 1)
    assert json.loads(payload) == {
        "items": [{"generation_id": "generation-1", "status": "queued"}],
        "count": 1,
        "has_more": True,
    }
    assert next_page == "/videohistory cursor-next"


def test_video_status_command_validates_uuid_and_returns_owner_scoped_status():
    generation_id = "12345678-1234-4234-8234-123456789abc"

    class FakeHub:
        async def get_video_generation(self, telegram_user_id, requested_id):
            assert telegram_user_id == 123
            assert requested_id == generation_id
            return {"generation_id": generation_id, "status": "succeeded"}

    rendered = asyncio.run(_owner_hub_command(
        f"/videostatus {generation_id}", telegram_user_id=123, update_id=72,
        hub=FakeHub(), settings=_settings(enabled=True)
    ))
    assert json.loads(rendered)["status"] == "succeeded"

    invalid = asyncio.run(_owner_hub_command(
        "/videostatus invalid", telegram_user_id=123, update_id=73,
        hub=FakeHub(), settings=_settings(enabled=True)
    ))
    assert "UUID" in invalid


def test_video_cancel_command_never_claims_active_provider_work_was_cancelled():
    generation_id = "12345678-1234-4234-8234-123456789abc"

    class FakeHub:
        async def cancel_video_generation(self, telegram_user_id, requested_id):
            assert telegram_user_id == 123
            assert requested_id == generation_id
            raise HubClientError("active provider work", status_code=409)

    rendered = asyncio.run(_owner_hub_command(
        f"/videocancel {generation_id}", telegram_user_id=123, update_id=74,
        hub=FakeHub(), settings=_settings(enabled=True)
    ))
    assert "پیش از ارسال" in rendered


def test_command_menu_registers_public_commands_and_owner_only_commands_per_chat():
    class FakeAPI:
        def __init__(self):
            self.calls = []

        async def set_my_commands(self, commands, *, scope=None):
            self.calls.append((commands, scope))

    api = FakeAPI()
    asyncio.run(_register_command_menu(api, {900, 100}))

    assert api.calls[0][1] == {"type": "all_private_chats"}
    assert [call[1]["chat_id"] for call in api.calls[1:]] == [100, 900]
    public_names = {item["command"] for item in api.calls[0][0]}
    owner_names = {item["command"] for item in api.calls[1][0]}
    assert public_names == {
        "start", "help", "draw", "poll", "quiz", "irnid",
        "zipinfo", "pdfcompress", "ocr", "qr", "gray", "blur",
        "sharpen", "rotate", "webp", "wordle", "trivia",
        "profile", "achievements", "leaderboard", "export",
    }
    assert {"analytics", "export", "videoproviders", "videohistory", "videostatus", "videocancel"} <= owner_names
    assert "analyze" in owner_names
    assert "analyze" not in public_names


def test_command_menu_registration_continues_after_one_owner_scope_failure():
    class FakeAPI:
        def __init__(self):
            self.calls = []

        async def set_my_commands(self, commands, *, scope=None):
            self.calls.append(scope)
            if scope == {"type": "chat", "chat_id": 100}:
                raise TelegramAPIError("chat scope unavailable")

    api = FakeAPI()
    asyncio.run(_register_command_menu(api, {100, 200}))

    assert api.calls == [
        {"type": "all_private_chats"},
        {"type": "chat", "chat_id": 100},
        {"type": "chat", "chat_id": 200},
    ]


def test_task_watch_commands_register_list_and_remove_only_the_calling_owner(tmp_path):
    task_id = "12345678-1234-4234-8234-123456789abc"
    store = TaskWatchStore(tmp_path / "task-watches.json")
    store.load()

    class FakeHub:
        async def get_task(self, telegram_user_id, requested_id):
            assert telegram_user_id == 123
            assert requested_id == task_id
            return {"task_id": task_id, "status": "running"}

    hub = FakeHub()
    registered = asyncio.run(_owner_hub_command(
        f"/taskwatch {task_id}",
        telegram_user_id=123,
        update_id=40,
        hub=hub,
        settings=_settings(enabled=True),
        task_watches=store,
    ))
    assert "پایش وضعیت وظیفه فعال شد" in registered
    assert len(store.list_for_user(123)) == 1
    assert store.list_for_user(456) == ()

    listed = asyncio.run(_owner_hub_command(
        "/taskwatches",
        telegram_user_id=123,
        update_id=41,
        hub=hub,
        settings=_settings(enabled=True),
        task_watches=store,
    ))
    assert json.loads(listed)["watches"] == [{"task_id": task_id, "status": "running"}]

    removed = asyncio.run(_owner_hub_command(
        f"/taskunwatch {task_id}",
        telegram_user_id=123,
        update_id=42,
        hub=hub,
        settings=_settings(enabled=True),
        task_watches=store,
    ))
    assert "متوقف شد" in removed
    assert store.list() == ()


def test_task_watch_command_rejects_terminal_tasks(tmp_path):
    task_id = "12345678-1234-4234-8234-123456789abc"
    store = TaskWatchStore(tmp_path / "task-watches.json")
    store.load()

    class FakeHub:
        async def get_task(self, *_args):
            return {"status": "succeeded"}

    result = asyncio.run(_owner_hub_command(
        f"/taskwatch {task_id}",
        telegram_user_id=123,
        update_id=43,
        hub=FakeHub(),
        settings=_settings(enabled=True),
        task_watches=store,
    ))
    assert "وضعیت نهایی" in result
    assert store.list() == ()


def test_task_watch_poll_notifies_status_changes_and_removes_terminal_watches(tmp_path):
    task_id = "12345678-1234-4234-8234-123456789abc"
    store = TaskWatchStore(tmp_path / "task-watches.json")
    store.load()
    store.add(task_id, 123, "running")

    class FakeHub:
        async def get_task(self, telegram_user_id, requested_id):
            assert telegram_user_id == 123
            assert requested_id == task_id
            return {"status": "succeeded"}

    class FakeAPI:
        def __init__(self):
            self.sent = []

        async def send_message(self, chat_id, text):
            self.sent.append((chat_id, text))

    api = FakeAPI()
    asyncio.run(_poll_task_watches(api, FakeHub(), store))

    assert len(api.sent) == 1
    assert api.sent[0][0] == 123
    assert "موفق" in api.sent[0][1]
    assert task_id in api.sent[0][1]
    assert store.list() == ()


def test_task_watch_poll_keeps_checkpoint_when_telegram_delivery_fails(tmp_path):
    task_id = "12345678-1234-4234-8234-123456789abc"
    store = TaskWatchStore(tmp_path / "task-watches.json")
    store.load()
    store.add(task_id, 123, "queued")

    class FakeHub:
        async def get_task(self, *_args):
            return {"status": "running"}

    class FailingAPI:
        async def send_message(self, *_args):
            raise TelegramAPIError("simulated failure")

    asyncio.run(_poll_task_watches(FailingAPI(), FakeHub(), store, now=1000))
    watch = store.list_for_user(123)[0]
    assert watch.last_status == "queued"
    assert watch.retry_count == 1
    assert watch.next_attempt_at == 1030


def test_task_watch_commands_are_owner_menu_only():
    commands = {item["command"] for item in OWNER_BOT_COMMANDS}
    assert {"taskwatch", "taskunwatch", "taskwatches"} <= commands
    assert {"/taskwatch", "/taskunwatch", "/taskwatches"} <= OWNER_HUB_COMMANDS
    assert {"taskplanwatch", "taskplancancel"} <= commands
    assert {"/taskplanwatch", "/taskplancancel"} <= OWNER_HUB_COMMANDS


def test_video_route_preview_command_is_read_only_and_requires_explicit_remote_consents():
    calls = []

    class FakeHub:
        async def preview_video_route(self, telegram_user_id, **payload):
            calls.append((telegram_user_id, payload))
            return {
                "decision": {"selected": False, "reason": "no_compatible_provider"},
                "execution": "not_started",
                "provider_submission_started": False,
            }

    hub = FakeHub()
    local = asyncio.run(_owner_hub_command(
        "/videoroute 10 9:16",
        telegram_user_id=123,
        update_id=80,
        hub=hub,
        settings=_settings(enabled=True),
    ))
    assert json.loads(local)["execution"] == "not_started"
    assert calls[-1] == (123, {
        "duration_seconds": 10,
        "aspect_ratio": "9:16",
        "resolution": "720p",
        "remote_processing_approved": False,
        "remote_spend_approved": False,
        "max_remote_cost_usd": 0.0,
    })

    hosted_preview = asyncio.run(_owner_hub_command(
        "/videoroute 10 9:16 720p remote-ok spend-ok 0.50",
        telegram_user_id=123,
        update_id=81,
        hub=hub,
        settings=_settings(enabled=True),
    ))
    assert json.loads(hosted_preview)["provider_submission_started"] is False
    assert calls[-1][1]["remote_processing_approved"] is True
    assert calls[-1][1]["remote_spend_approved"] is True
    assert calls[-1][1]["max_remote_cost_usd"] == 0.5

    before = len(calls)
    invalid = asyncio.run(_owner_hub_command(
        "/videoroute 10 9:16 720p remote-ok",
        telegram_user_id=123,
        update_id=82,
        hub=hub,
        settings=_settings(enabled=True),
    ))
    assert "روش استفاده" in invalid
    assert len(calls) == before


def test_video_route_preview_is_registered_only_for_owner_commands():
    assert "/videoroute" in OWNER_HUB_COMMANDS
    assert "videoroute" in {item["command"] for item in OWNER_BOT_COMMANDS}



def test_task_watch_poll_skips_watches_until_persisted_retry_deadline(tmp_path):
    task_id = "12345678-1234-4234-8234-123456789abc"
    store = TaskWatchStore(tmp_path / "task-watches.json")
    store.load()
    store.add(task_id, 123, "running")
    store.defer(task_id, 123, 1000)
    calls = []

    class FakeHub:
        async def get_task(self, *_args):
            calls.append("called")
            return {"status": "running"}

    class FakeAPI:
        async def send_message(self, *_args):
            raise AssertionError("An unchanged status must not send a notification")

    api = FakeAPI()
    hub = FakeHub()
    asyncio.run(_poll_task_watches(api, hub, store, now=1029))
    assert calls == []
    asyncio.run(_poll_task_watches(api, hub, store, now=1030))
    assert calls == ["called"]
    watch = store.list_for_user(123)[0]
    assert watch.retry_count == 0
    assert watch.next_attempt_at == 0


def test_task_watch_poll_defers_transient_hub_failures(tmp_path):
    task_id = "12345678-1234-4234-8234-123456789abc"
    store = TaskWatchStore(tmp_path / "task-watches.json")
    store.load()
    store.add(task_id, 123, "queued")

    class FailingHub:
        async def get_task(self, *_args):
            raise HubClientError("temporary failure", status_code=503)

    class FakeAPI:
        async def send_message(self, *_args):
            raise AssertionError("A failed Hub lookup must not notify")

    asyncio.run(_poll_task_watches(FakeAPI(), FailingHub(), store, now=500))
    watch = store.list_for_user(123)[0]
    assert watch.last_status == "queued"
    assert watch.retry_count == 1
    assert watch.next_attempt_at == 530



def test_memory_dream_command_uses_read_only_hub_preview():
    class FakeHub:
        async def preview_memory_dream(self, telegram_user_id, *, limit=100):
            assert telegram_user_id == 123
            assert limit == 100
            return {
                "engine": "deterministic_memory_review_v1",
                "proposal_count": 0,
                "state_changed": False,
                "proposals": [],
            }

    rendered = asyncio.run(_owner_hub_command(
        "/memorydream",
        telegram_user_id=123,
        update_id=99,
        hub=FakeHub(),
        settings=_settings(enabled=True),
    ))
    assert json.loads(rendered)["state_changed"] is False
    assert "/memorydream" in OWNER_HUB_COMMANDS



def test_memory_validation_command_uses_read_only_hub_preview():
    class FakeHub:
        async def preview_memory_validation(self, telegram_user_id, *, limit=100):
            assert telegram_user_id == 123
            assert limit == 100
            return {
                "engine": "deterministic_memory_validation_v1",
                "contradiction_count": 0,
                "unverified_count": 0,
                "state_changed": False,
            }

    rendered = asyncio.run(_owner_hub_command(
        "/memorycheck",
        telegram_user_id=123,
        update_id=100,
        hub=FakeHub(),
        settings=_settings(enabled=True),
    ))
    assert json.loads(rendered)["state_changed"] is False
    assert "/memorycheck" in OWNER_HUB_COMMANDS


def test_memory_entry_and_explicit_approval_commands_are_owner_scoped():
    from el_ai.integrations.hub import HubClientError

    memory_id = "12345678-1234-4234-8234-123456789abc"

    class FakeHub:
        async def get_memory_entry(self, telegram_user_id, requested_id):
            assert telegram_user_id == 123
            assert requested_id == memory_id
            return {
                "memory_id": memory_id,
                "category": "preferences",
                "content": "Concise summaries are preferred",
                "verification_status": "user_authored",
            }

        async def approve_memory_entry(self, telegram_user_id, requested_id):
            assert telegram_user_id == 123
            assert requested_id == memory_id
            return {"memory_id": memory_id, "changed": True}

    inspected = asyncio.run(_owner_hub_command(
        f"/memoryentry {memory_id}",
        telegram_user_id=123,
        update_id=80,
        hub=FakeHub(),
        settings=_settings(enabled=True),
    ))
    assert json.loads(inspected)["content"] == "Concise summaries are preferred"

    approved = asyncio.run(_owner_hub_command(
        f"/memoryapprove {memory_id}",
        telegram_user_id=123,
        update_id=81,
        hub=FakeHub(),
        settings=_settings(enabled=True),
    ))
    assert "تأیید صریح مالک" in approved

    invalid = asyncio.run(_owner_hub_command(
        "/memoryapprove not-a-uuid",
        telegram_user_id=123,
        update_id=82,
        hub=FakeHub(),
        settings=_settings(enabled=True),
    ))
    assert "UUID" in invalid

    class ScopeDeniedHub(FakeHub):
        async def approve_memory_entry(self, telegram_user_id, requested_id):
            raise HubClientError("scope denied", status_code=403)

    denied = asyncio.run(_owner_hub_command(
        f"/memoryapprove {memory_id}",
        telegram_user_id=123,
        update_id=83,
        hub=ScopeDeniedHub(),
        settings=_settings(enabled=True),
    ))
    assert "memory:write" in denied

def test_task_progress_command_renders_bounded_timeline_and_safe_next_page():
    task_id = "12345678-1234-4234-8234-123456789abc"

    class FakeHub:
        async def get_task(self, telegram_user_id, requested_id):
            assert telegram_user_id == 123
            assert requested_id == task_id
            return {
                "task_id": task_id,
                "task_type": "demo.echo",
                "status": "running",
                "created_at": "2026-11-20T10:00:00+00:00",
                "updated_at": "2026-11-20T10:05:00+00:00",
            }

        async def get_task_history(self, telegram_user_id, requested_id, *, limit=20, cursor=None):
            assert telegram_user_id == 123
            assert requested_id == task_id
            assert limit == 10
            assert cursor is None
            return {
                "events": [
                    {
                        "event_type": "worker.task_started",
                        "outcome": "running",
                        "created_at": "2026-11-20T10:05:00+00:00",
                        "metadata": {"private_payload": "must-not-appear"},
                    },
                    {
                        "event_type": "task.submitted",
                        "outcome": "queued",
                        "created_at": "2026-11-20T10:00:00+00:00",
                        "metadata": {"internal": "hidden"},
                    },
                ],
                "has_more": True,
                "next_cursor": "cursor-next_123",
            }

    rendered = asyncio.run(_owner_hub_command(
        f"/taskprogress {task_id}",
        telegram_user_id=123,
        update_id=101,
        hub=FakeHub(),
        settings=_settings(enabled=True),
    ))

    assert "گزارش پیشرفت وظیفه" in rendered
    assert "وضعیت: در حال اجرا" in rendered
    assert "demo.echo" in rendered
    assert "اجرای وظیفه آغاز شد" in rendered
    assert "وظیفه ثبت شد" in rendered
    assert "must-not-appear" not in rendered
    assert "internal" not in rendered
    assert f"/taskhistory {task_id} cursor-next_123" in rendered
    assert "/taskprogress" in OWNER_HUB_COMMANDS
    assert any(item["command"] == "taskprogress" for item in OWNER_BOT_COMMANDS)


def test_task_progress_command_validates_ids_and_handles_missing_tasks():
    from el_ai.integrations.hub import HubClientError

    class FakeHub:
        async def get_task(self, *_args):
            raise HubClientError("not found", status_code=404)

    invalid = asyncio.run(_owner_hub_command(
        "/taskprogress not-a-uuid",
        telegram_user_id=123,
        update_id=102,
        hub=FakeHub(),
        settings=_settings(enabled=True),
    ))
    assert "UUID" in invalid

    missing = asyncio.run(_owner_hub_command(
        "/taskprogress 12345678-1234-4234-8234-123456789abc",
        telegram_user_id=123,
        update_id=103,
        hub=FakeHub(),
        settings=_settings(enabled=True),
    ))
    assert "وظیفه پیدا نشد" in missing


def test_task_plan_preview_is_local_owner_scoped_and_does_not_submit_tasks(tmp_path):
    from el_ai.telegram.task_plan import TaskPlanStore

    store = TaskPlanStore(tmp_path / "task-plans.json")

    class FakeHub:
        async def create_task(self, *_args, **_kwargs):
            raise AssertionError("Preview must not submit Hub tasks")

    preview = asyncio.run(_owner_hub_command(
        "/taskplan demo.echo | prepare inputs ; run validation ; summarize results",
        telegram_user_id=123,
        update_id=110,
        hub=FakeHub(),
        settings=_settings(enabled=True),
        task_plans=store,
    ))
    plan_id = preview.split("شناسه طرح: ", 1)[1].splitlines()[0]
    assert "هیچ وظیفه‌ای به Hub ارسال نشده است" in preview
    assert "/taskplanrun " + plan_id in preview
    assert store.get_for_user(plan_id, 123).submitted_count == 0
    assert store.get_for_user(plan_id, 456) is None

    listed = asyncio.run(_owner_hub_command(
        "/taskplans",
        telegram_user_id=123,
        update_id=111,
        hub=FakeHub(),
        settings=_settings(enabled=True),
        task_plans=store,
    ))
    payload = json.loads(listed)
    assert payload["count"] == 1
    assert payload["plans"][0]["submitted_steps"] == 0
    assert "/taskplan" in OWNER_HUB_COMMANDS
    assert "/taskplanrun" in OWNER_HUB_COMMANDS
    assert any(item["command"] == "taskplanrun" for item in OWNER_BOT_COMMANDS)


def test_task_plan_submission_resumes_after_ambiguous_hub_outcome_without_duplicates(tmp_path):
    from uuid import NAMESPACE_URL, uuid5

    from el_ai.telegram.task_plan import TaskPlanStore
    from el_ai.telegram.task_plan_orchestrator import advance_ready_plan_steps
    from el_ai.telegram.task_watch import TaskWatchStore

    store = TaskPlanStore(tmp_path / "task-plans.json")
    watches = TaskWatchStore(tmp_path / "task-watches.json")

    class FakeHub:
        def __init__(self):
            self.records = {}
            self.tasks = {}
            self.calls = []
            self.ambiguous_once = True

        async def create_task(self, telegram_user_id, task_type, description, *, idempotency_key):
            assert telegram_user_id == 123
            assert task_type == "demo.echo"
            self.calls.append(idempotency_key)
            if idempotency_key in self.records:
                return self.records[idempotency_key]
            result = {
                "task_id": str(uuid5(NAMESPACE_URL, idempotency_key)),
                "status": "queued",
                "description": description,
            }
            self.records[idempotency_key] = result
            self.tasks[result["task_id"]] = {"status": "queued"}
            if idempotency_key.endswith("-1") and self.ambiguous_once:
                self.ambiguous_once = False
                raise HubClientError("ambiguous network outcome")
            return result

        async def get_task(self, telegram_user_id, task_id):
            assert telegram_user_id == 123
            return self.tasks[task_id]

    hub = FakeHub()
    preview = asyncio.run(_owner_hub_command(
        "/taskplan demo.echo | first step ; second step ; third step",
        telegram_user_id=123,
        update_id=112,
        hub=hub,
        settings=_settings(enabled=True),
        task_plans=store,
    ))
    plan_id = preview.split("شناسه طرح: ", 1)[1].splitlines()[0]

    interrupted = asyncio.run(_owner_hub_command(
        f"/taskplanrun {plan_id}",
        telegram_user_id=123,
        update_id=113,
        hub=hub,
        settings=_settings(enabled=True),
        task_plans=store,
        task_watches=watches,
    ))
    assert "0 از 3" in interrupted
    assert store.get_for_user(plan_id, 123).submitted_count == 0

    resumed = asyncio.run(_owner_hub_command(
        f"/taskplanrun {plan_id}",
        telegram_user_id=123,
        update_id=114,
        hub=hub,
        settings=_settings(enabled=True),
        task_plans=store,
        task_watches=watches,
    ))
    assert "مراحل ریشهٔ طرح به Hub ارسال شدند" in resumed
    plan = store.get_for_user(plan_id, 123)
    assert plan is not None and plan.submitted_count == 1
    first_task_id = plan.steps[0].task_id
    assert first_task_id is not None

    hub.tasks[first_task_id] = {"status": "succeeded"}
    first_advance = asyncio.run(advance_ready_plan_steps(hub, store, watches, {123}))
    assert [(event.kind, event.step_index) for event in first_advance] == [("submitted", 1)]
    plan = store.get_for_user(plan_id, 123)
    assert plan is not None and plan.submitted_count == 2
    second_task_id = plan.steps[1].task_id
    assert second_task_id is not None

    hub.tasks[second_task_id] = {"status": "succeeded"}
    second_advance = asyncio.run(advance_ready_plan_steps(hub, store, watches, {123}))
    assert [(event.kind, event.step_index) for event in second_advance] == [("submitted", 2)]
    plan = store.get_for_user(plan_id, 123)
    assert plan is not None and plan.submitted_count == 3
    assert len(hub.records) == 3

    repeated = asyncio.run(_owner_hub_command(
        f"/taskplanrun {plan_id}",
        telegram_user_id=123,
        update_id=115,
        hub=hub,
        settings=_settings(enabled=True),
        task_plans=store,
        task_watches=watches,
    ))
    assert "مراحل ریشهٔ طرح به Hub ارسال شدند" in repeated
    assert len(hub.records) == 3
    assert hub.calls == [
        f"telegram-plan-{plan_id}-1",
        f"telegram-plan-{plan_id}-1",
        f"telegram-plan-{plan_id}-2",
        f"telegram-plan-{plan_id}-3",
    ]



def test_task_plan_commands_reject_invalid_input_and_foreign_plan_access(tmp_path):
    from el_ai.telegram.task_plan import TaskPlanStore

    store = TaskPlanStore(tmp_path / "task-plans.json")

    class FakeHub:
        async def create_task(self, *_args, **_kwargs):
            raise AssertionError("Invalid or foreign plan must not submit")

    invalid = asyncio.run(_owner_hub_command(
        "/taskplan invalid type | one ; two",
        telegram_user_id=123,
        update_id=116,
        hub=FakeHub(),
        settings=_settings(enabled=True),
        task_plans=store,
    ))
    assert "طرح معتبر نیست" in invalid
    assert store.list_for_user(123) == ()

    preview = asyncio.run(_owner_hub_command(
        "/taskplan demo.echo | one ; two",
        telegram_user_id=123,
        update_id=117,
        hub=FakeHub(),
        settings=_settings(enabled=True),
        task_plans=store,
    ))
    plan_id = preview.split("شناسه طرح: ", 1)[1].splitlines()[0]
    foreign = asyncio.run(_owner_hub_command(
        f"/taskplanrun {plan_id}",
        telegram_user_id=456,
        update_id=118,
        hub=FakeHub(),
        settings=_settings(enabled=True),
        task_plans=store,
    ))
    assert "پیدا نشد" in foreign
    assert store.get_for_user(plan_id, 123).submitted_count == 0



def test_task_plan_status_reports_each_step_without_exposing_task_payloads(tmp_path):
    from el_ai.telegram.task_plan import TaskPlanStore

    store = TaskPlanStore(tmp_path / "task-plans.json")
    plan = store.create(123, "demo.echo", ["first", "second", "third"])
    first_id = "12345678-1234-4234-8234-123456789abc"
    second_id = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa"
    store.mark_submitted(plan.plan_id, 123, 0, first_id)
    store.mark_submitted(plan.plan_id, 123, 1, second_id)

    class FakeHub:
        async def get_task(self, telegram_user_id, task_id):
            assert telegram_user_id == 123
            if task_id == first_id:
                return {"status": "running", "result": "private-result"}
            if task_id == second_id:
                return {"status": "succeeded", "output": "private-output"}
            raise AssertionError("Unexpected task ID")

    rendered = asyncio.run(_owner_hub_command(
        f"/taskplanstatus {plan.plan_id}",
        telegram_user_id=123,
        update_id=120,
        hub=FakeHub(),
        settings=_settings(enabled=True),
        task_plans=store,
    ))
    assert "2 از 3" in rendered
    assert "در حال اجرا" in rendered
    assert "موفق" in rendered
    assert "در انتظار موفقیت پیش‌نیازها" in rendered
    assert "private-result" not in rendered
    assert "private-output" not in rendered
    assert "/taskplanstatus" in OWNER_HUB_COMMANDS
    assert any(item["command"] == "taskplanstatus" for item in OWNER_BOT_COMMANDS)


def test_task_plan_watch_registers_all_active_steps_atomically_and_skips_terminal_steps(tmp_path):
    from el_ai.telegram.task_plan import TaskPlanStore

    plan_store = TaskPlanStore(tmp_path / "task-plans.json")
    watch_store = TaskWatchStore(tmp_path / "task-watches.json")
    plan = plan_store.create(123, "demo.echo", ["first", "second", "third"])
    task_ids = [
        "12345678-1234-4234-8234-123456789abc",
        "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa",
        "bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb",
    ]
    for index, task_id in enumerate(task_ids):
        plan_store.mark_submitted(plan.plan_id, 123, index, task_id)

    class FakeHub:
        async def get_task(self, telegram_user_id, task_id):
            assert telegram_user_id == 123
            return {
                task_ids[0]: {"status": "running"},
                task_ids[1]: {"status": "succeeded"},
                task_ids[2]: {"status": "queued"},
            }[task_id]

    rendered = asyncio.run(_owner_hub_command(
        f"/taskplanwatch {plan.plan_id}",
        telegram_user_id=123,
        update_id=130,
        hub=FakeHub(),
        settings=_settings(enabled=True),
        task_plans=plan_store,
        task_watches=watch_store,
    ))

    assert "پایش جدید: 2" in rendered
    assert "مراحل نهایی: 1" in rendered
    assert {item.task_id for item in watch_store.list_for_user(123)} == {task_ids[0], task_ids[2]}
    repeated = asyncio.run(_owner_hub_command(
        f"/taskplanwatch {plan.plan_id}",
        telegram_user_id=123,
        update_id=131,
        hub=FakeHub(),
        settings=_settings(enabled=True),
        task_plans=plan_store,
        task_watches=watch_store,
    ))
    assert "پایش جدید: 0" in repeated
    assert "از قبل فعال: 2" in repeated


def test_task_plan_watch_keeps_partial_availability_visible_without_partial_storage_failure(tmp_path):
    from el_ai.telegram.task_plan import TaskPlanStore

    plan_store = TaskPlanStore(tmp_path / "task-plans.json")
    watch_store = TaskWatchStore(tmp_path / "task-watches.json")
    plan = plan_store.create(123, "demo.echo", ["first", "second"])
    task_ids = [
        "12345678-1234-4234-8234-123456789abc",
        "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa",
    ]
    for index, task_id in enumerate(task_ids):
        plan_store.mark_submitted(plan.plan_id, 123, index, task_id)

    class FakeHub:
        async def get_task(self, telegram_user_id, task_id):
            if task_id == task_ids[0]:
                return {"status": "running"}
            raise HubClientError("not found", status_code=404)

    rendered = asyncio.run(_owner_hub_command(
        f"/taskplanwatch {plan.plan_id}",
        telegram_user_id=123,
        update_id=132,
        hub=FakeHub(),
        settings=_settings(enabled=True),
        task_plans=plan_store,
        task_watches=watch_store,
    ))

    assert "پایش جدید: 1" in rendered
    assert "در دسترس نبود: 1" in rendered
    assert [item.task_id for item in watch_store.list_for_user(123)] == [task_ids[0]]


def test_task_plan_cancel_requires_confirmation_and_continues_after_partial_failures(tmp_path):
    from el_ai.telegram.task_plan import TaskPlanStore

    plan_store = TaskPlanStore(tmp_path / "task-plans.json")
    plan = plan_store.create(123, "demo.echo", ["first", "second", "third", "not submitted"])
    task_ids = [
        "12345678-1234-4234-8234-123456789abc",
        "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa",
        "bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb",
    ]
    for index, task_id in enumerate(task_ids):
        plan_store.mark_submitted(plan.plan_id, 123, index, task_id)

    class FakeHub:
        def __init__(self):
            self.calls = []

        async def cancel_task(self, telegram_user_id, task_id):
            assert telegram_user_id == 123
            self.calls.append(task_id)
            if task_id == task_ids[0]:
                return {"status": "cancelled"}
            if task_id == task_ids[1]:
                raise HubClientError("not cancellable", status_code=409)
            raise HubClientError("not found", status_code=404)

    hub = FakeHub()
    missing_confirmation = asyncio.run(_owner_hub_command(
        f"/taskplancancel {plan.plan_id}",
        telegram_user_id=123,
        update_id=133,
        hub=hub,
        settings=_settings(enabled=True),
        task_plans=plan_store,
    ))
    assert "CONFIRM" in missing_confirmation
    assert hub.calls == []

    rendered = asyncio.run(_owner_hub_command(
        f"/taskplancancel {plan.plan_id} CONFIRM",
        telegram_user_id=123,
        update_id=134,
        hub=hub,
        settings=_settings(enabled=True),
        task_plans=plan_store,
    ))
    assert len(hub.calls) == 3
    assert "لغوشده: 1 از 3" in rendered
    assert "درحال‌اجرا یا نهایی" in rendered
    assert "پیدا نشد" in rendered
    assert "/taskplanstatus " + plan.plan_id in rendered


def test_task_watch_notifications_include_safe_progress_timeline(tmp_path):
    task_id = "12345678-1234-4234-8234-123456789abc"
    store = TaskWatchStore(tmp_path / "task-watches.json")
    store.load()
    store.add(task_id, 123, "queued")

    class FakeHub:
        async def get_task(self, telegram_user_id, requested_id):
            assert telegram_user_id == 123
            assert requested_id == task_id
            return {
                "task_id": task_id,
                "task_type": "demo.echo",
                "status": "running",
                "updated_at": "2026-11-20T10:05:00+00:00",
            }

        async def get_task_history(self, telegram_user_id, requested_id, *, limit=20, cursor=None):
            assert telegram_user_id == 123
            assert requested_id == task_id
            assert limit == 5
            return {
                "events": [{
                    "event_type": "worker.task_started",
                    "outcome": "running",
                    "created_at": "2026-11-20T10:05:00+00:00",
                    "metadata": {"private_payload": "must-not-appear"},
                }],
                "has_more": False,
                "next_cursor": None,
            }

    class FakeAPI:
        def __init__(self):
            self.sent = []

        async def send_message(self, chat_id, text):
            self.sent.append((chat_id, text))

    api = FakeAPI()
    asyncio.run(_poll_task_watches(api, FakeHub(), store, now=100))
    assert len(api.sent) == 1
    assert api.sent[0][0] == 123
    assert "گزارش پیشرفت وظیفه" in api.sent[0][1]
    assert "اجرای وظیفه آغاز شد" in api.sent[0][1]
    assert "must-not-appear" not in api.sent[0][1]
    assert store.list_for_user(123)[0].last_status == "running"


def test_ai_agent_plan_command_uses_local_by_default_and_never_submits_tasks(tmp_path):
    from el_ai.telegram.task_plan import TaskPlanStore

    store = TaskPlanStore(tmp_path / "agent-plans.json")
    calls = []

    class FakeHub:
        async def preview_agent_plan(self, telegram_user_id, goal, *, provider_mode):
            calls.append((telegram_user_id, goal, provider_mode))
            return {
                "provider_mode": provider_mode,
                "provider": "local-test",
                "steps": [
                    {"description": "نیازمندی‌ها را مشخص کن"},
                    {"description": "پیاده‌سازی و آزمایش را انجام بده"},
                ],
                "execution_started": False,
                "tasks_created": 0,
            }

        async def create_task(self, *_args, **_kwargs):
            raise AssertionError("AI plan preview must never submit Hub tasks")

    hub = FakeHub()
    local = asyncio.run(_owner_hub_command(
        "/agentplan demo.build | یک ابزار ساده برای مدیریت یادداشت بساز",
        telegram_user_id=123,
        update_id=130,
        hub=hub,
        settings=_settings(enabled=True),
        task_plans=store,
    ))
    plan_id = local.split("شناسه طرح: ", 1)[1].splitlines()[0]
    assert calls == [(123, "یک ابزار ساده برای مدیریت یادداشت بساز", "local")]
    assert "هیچ وظیفه‌ای ایجاد یا اجرا نشده است" in local
    assert "/taskplanrun " + plan_id in local
    assert store.get_for_user(plan_id, 123).submitted_count == 0

    remote = asyncio.run(_owner_hub_command(
        "/agentplan remote demo.build | یک ابزار را بررسی کن",
        telegram_user_id=123,
        update_id=131,
        hub=hub,
        settings=_settings(enabled=True),
        task_plans=store,
    ))
    assert calls[-1] == (123, "یک ابزار را بررسی کن", "remote")
    assert "ممکن است هزینهٔ ارائه‌دهنده اعمال شود" in remote
    assert "/agentplan" in OWNER_HUB_COMMANDS
    assert any(item["command"] == "agentplan" for item in OWNER_BOT_COMMANDS)


def test_ai_agent_plan_command_rejects_oversized_goal_before_provider_call(tmp_path):
    from el_ai.telegram.task_plan import TaskPlanStore

    calls = []

    class FakeHub:
        async def preview_agent_plan(self, *_args, **_kwargs):
            calls.append(True)
            raise AssertionError("oversized goals must be rejected before provider use")

    response = asyncio.run(_owner_hub_command(
        "/agentplan demo.build | " + ("x" * 1_001),
        telegram_user_id=123,
        update_id=132,
        hub=FakeHub(),
        settings=_settings(enabled=True),
        task_plans=TaskPlanStore(tmp_path / "agent-plans.json"),
    ))

    assert "حداکثر ۱۰۰۰ نویسه" in response
    assert calls == []



def _bridge_job(payload, *, chat_id=123, user_id=123, job_id="c4b7d9a1-8f21-4c62-9a31-2b6d8e0f4a55"):
    return BridgeJob(
        job_id=job_id,
        chat_id=chat_id,
        telegram_user_id=user_id,
        payload=payload,
        attempts=1,
        lease_token="a" * 64,
    )


def test_client_id_cli_uses_stable_state_identity(monkeypatch, tmp_path, capsys):
    requested = []

    def load_identity(state_dir):
        requested.append(state_dir)
        return "12345678-1234-4234-8234-123456789abc"

    monkeypatch.setattr("el_ai.main.load_dotenv", lambda **_kwargs: None)
    monkeypatch.setattr("el_ai.main.load_or_create_client_id", load_identity)
    monkeypatch.setenv("EL_AI_STATE_DIR", str(tmp_path / "state"))
    monkeypatch.setattr("sys.argv", ["el-ai", "client-id"])

    main()

    assert requested == [tmp_path / "state"]
    assert capsys.readouterr().out.strip() == "EL_AI client ID: 12345678-1234-4234-8234-123456789abc"


def test_bridge_job_uses_unique_stable_idempotency_seeds():
    first = _bridge_job({"command": "status"})
    second = _bridge_job(
        {"command": "status"},
        job_id="d4b7d9a1-8f21-4c62-9a31-2b6d8e0f4a56",
    )

    first_seed = _bridge_update_id(first)
    second_seed = _bridge_update_id(second)

    assert first_seed == _bridge_update_id(first)
    assert first_seed != second_seed
    assert isinstance(first_seed, int)
    assert isinstance(second_seed, int)


def test_bridge_job_maps_only_the_documented_owner_commands():
    owners = frozenset({123})
    assert _bridge_job_command(_bridge_job({"command": "status"}), owners) == "/hub"
    assert _bridge_job_command(_bridge_job({"command": "tasks"}), owners) == "/tasks"
    assert _bridge_job_command(
        _bridge_job({"command": "pair", "pairing_code": "P" * 32}), owners
    ) == "/pair " + "P" * 32


def test_bridge_job_maps_only_read_only_local_agent_dispatch_text():
    owners = frozenset({123})
    for command in ("/winstatus", "/wintasks", "/wintasks 5"):
        assert _bridge_job_command(
            _bridge_job({"command": "dispatch", "text": command}),
            owners,
        ) == command

    for command in (
        "/winopen notepad CONFIRM",
        "/wincancel 12345678-1234-4234-8234-123456789abc CONFIRM",
        "/winprocesses",
        "/shell whoami",
        "/python print(1)",
    ):
        assert _bridge_job_command(
            _bridge_job({"command": "dispatch", "text": command}),
            owners,
        ) is None

    assert BRIDGE_AGENT_COMMANDS == frozenset({"/winstatus", "/wintasks"})


def test_bridge_job_maps_only_allowlisted_owner_dispatch_text():
    owners = frozenset({123})
    text = "/memory بررسی طرح‌های قبلی"

    assert _bridge_job_command(
        _bridge_job({"command": "dispatch", "text": text}),
        owners,
    ) == text
    assert _bridge_job_command(
        _bridge_job({"command": "dispatch", "text": "/memory@MR_SIAVASH_EL_IR_BOT"}),
        owners,
    ) == "/memory@MR_SIAVASH_EL_IR_BOT"
    assert _bridge_job_command(
        _bridge_job({"command": "dispatch", "text": "/tasks"}),
        owners,
    ) == "/tasks"
    assert _bridge_job_command(
        _bridge_job({"command": "dispatch", "text": "/doctor"}),
        owners,
    ) == "/doctor"
    assert _bridge_job_command(
        _bridge_job({"command": "dispatch", "text": "/doctor"}, user_id=456),
        owners,
    ) is None


def test_bridge_job_rejects_unsafe_or_unapproved_dispatch_text():
    owners = frozenset({123})
    invalid_payloads = [
        {"command": "dispatch"},
        {"command": "dispatch", "text": 123},
        {"command": "dispatch", "text": ""},
        {"command": "dispatch", "text": " /memory"},
        {"command": "dispatch", "text": "/memory "},
        {"command": "dispatch", "text": "/memory" + chr(10) + "secret"},
        {"command": "dispatch", "text": "/memory" + chr(127)},
        {"command": "dispatch", "text": "/taskwatch 12345678-1234-4234-8234-123456789abc"},
        {"command": "dispatch", "text": "/videorenderdownload 12345678-1234-4234-8234-123456789abc"},
        {"command": "dispatch", "text": "/memory " + "😀" * 2045},
        {"command": "dispatch", "text": "/pair " + "P" * 32},
        {"command": "dispatch", "text": "/memory " + "x" * 4089},
        {"command": "dispatch", "text": "/memory", "extra": True},
    ]

    for payload in invalid_payloads:
        assert _bridge_job_command(_bridge_job(payload), owners) is None


def test_bridge_job_dispatch_rejects_non_owner_and_non_private_chat():
    payload = {"command": "dispatch", "text": "/memory"}
    owners = frozenset({123})

    assert _bridge_job_command(
        _bridge_job(payload, user_id=999),
        owners,
    ) is None
    assert _bridge_job_command(
        _bridge_job(payload, chat_id=-100, user_id=123),
        owners,
    ) is None


def test_bridge_dispatch_allowlist_is_supported_by_the_owner_command_router():
    assert BRIDGE_OWNER_COMMANDS <= OWNER_HUB_COMMANDS
    owners = frozenset({123})

    for command in BRIDGE_OWNER_COMMANDS:
        assert _bridge_job_command(
            _bridge_job({"command": "dispatch", "text": command}),
            owners,
        ) == command


def test_bridge_job_rejects_unknown_extra_fields_and_non_private_chats():
    owners = frozenset({123})
    assert _bridge_job_command(
        _bridge_job({"command": "status", "extra": "ignored"}), owners
    ) is None
    assert _bridge_job_command(
        _bridge_job({"command": "memory"}), owners
    ) is None
    assert _bridge_job_command(
        _bridge_job({"command": ["status"]}), owners
    ) is None
    assert _bridge_job_command(
        _bridge_job({"command": "status"}, chat_id=-100, user_id=123), owners
    ) is None
    assert _bridge_job_command(
        _bridge_job({"command": "status"}, user_id=999), owners
    ) is None
    assert _bridge_job_command(
        _bridge_job({"command": "pair", "pairing_code": "invalid code"}), owners
    ) is None
    assert _bridge_job_command(
        _bridge_job({"command": "pair", "pairing_code": "short"}), owners
    ) is None



def test_bridge_transport_does_not_start_local_telegram_polling(monkeypatch):
    settings = Settings(
        telegram_bot_token=None,
        owner_ids=frozenset({123}),
        telegram_transport="cloudflare_bridge",
        telegram_bridge_url="https://bridge.example.test",
        telegram_bridge_shared_secret="x" * 40,
        hub_api_base_url="https://hub.example.test",
        hub_integration_enabled=True,
    )
    called = []

    async def bridge_runtime(received):
        called.append(received)

    def unexpected_local_polling(*_args, **_kwargs):
        raise AssertionError("Local Telegram polling must not start in bridge mode")

    monkeypatch.setattr("el_ai.main._run_cloudflare_bridge", bridge_runtime)
    monkeypatch.setattr("el_ai.main.TelegramBotAPI", unexpected_local_polling)

    asyncio.run(run(settings))

    assert called == [settings]



def test_main_loads_dotenv_without_overriding_process_environment(monkeypatch):
    calls = []
    monkeypatch.setattr("el_ai.main.load_dotenv", lambda **kwargs: calls.append(kwargs))
    monkeypatch.setattr("sys.argv", ["el-ai", "doctor"])
    monkeypatch.setattr("el_ai.doctor.main", lambda json_output: 0)

    try:
        main()
    except SystemExit as exc:
        assert exc.code == 0

    assert calls == [{"override": False}]



def test_task_plan_pause_and_resume_are_owner_scoped_and_resume_requires_confirmation(tmp_path):
    now = int(time.time())
    plans = TaskPlanStore(tmp_path / "task-plans.json")
    plan = plans.create(123, "demo.echo", ["prepare", "publish"], now=now)
    plans.mark_submitted(plan.plan_id, 123, 0, "12345678-1234-4234-8234-123456789abc")

    class FakeHub:
        pass

    hub = FakeHub()
    paused = asyncio.run(_owner_hub_command(
        f"/taskplanpause {plan.plan_id}",
        telegram_user_id=123,
        update_id=200,
        hub=hub,
        settings=_settings(enabled=True),
        task_plans=plans,
    ))
    assert "در حالت مکث" in paused
    assert plans.get_for_user(plan.plan_id, 123, now=now + 1).paused is True

    unconfirmed = asyncio.run(_owner_hub_command(
        f"/taskplanresume {plan.plan_id}",
        telegram_user_id=123,
        update_id=201,
        hub=hub,
        settings=_settings(enabled=True),
        task_plans=plans,
    ))
    assert "CONFIRM" in unconfirmed
    assert plans.get_for_user(plan.plan_id, 123, now=now + 2).paused is True

    foreign = asyncio.run(_owner_hub_command(
        f"/taskplanresume {plan.plan_id} CONFIRM",
        telegram_user_id=456,
        update_id=202,
        hub=hub,
        settings=_settings(enabled=True),
        task_plans=plans,
    ))
    assert "طرح پیدا نشد" in foreign

    resumed = asyncio.run(_owner_hub_command(
        f"/taskplanresume {plan.plan_id} CONFIRM",
        telegram_user_id=123,
        update_id=203,
        hub=hub,
        settings=_settings(enabled=True),
        task_plans=plans,
    ))
    assert "مکث طرح برداشته شد" in resumed
    assert plans.get_for_user(plan.plan_id, 123, now=now + 3).paused is False


def test_task_plan_cannot_be_paused_before_explicit_start(tmp_path):
    now = int(time.time())
    plans = TaskPlanStore(tmp_path / "task-plans.json")
    plan = plans.create(123, "demo.echo", ["prepare", "publish"], now=now)

    class FakeHub:
        pass

    rendered = asyncio.run(_owner_hub_command(
        f"/taskplanpause {plan.plan_id}",
        telegram_user_id=123,
        update_id=204,
        hub=FakeHub(),
        settings=_settings(enabled=True),
        task_plans=plans,
    ))
    assert "هنوز شروع نشده" in rendered
    assert plans.get_for_user(plan.plan_id, 123, now=now + 1).paused is False


def test_task_plan_pause_controls_are_owner_menu_only():
    commands = {item["command"] for item in OWNER_BOT_COMMANDS}
    assert {"taskplanpause", "taskplanresume", "taskplanevaluate"} <= commands
    assert {"/taskplanpause", "/taskplanresume", "/taskplanevaluate"} <= OWNER_HUB_COMMANDS

def test_cloudflare_bridge_persists_owner_task_plans_in_private_state_dir(tmp_path, monkeypatch):
    settings = Settings(
        telegram_bot_token=None,
        owner_ids=frozenset({123}),
        telegram_transport="cloudflare_bridge",
        telegram_bridge_url="https://bridge.example.test",
        telegram_bridge_shared_secret="x" * 40,
        hub_api_base_url="https://hub.example.test",
        hub_integration_enabled=True,
        state_dir=tmp_path,
    )
    replies = []

    class FakeHub:
        async def close(self):
            return None

    class FakeBridgeWorker:
        def __init__(self, _bridge, handler):
            self.handler = handler

        async def run(self, stop):
            replies.append(await self.handler(_bridge_job({
                "command": "dispatch",
                "text": "/taskplan demo.echo | prepare ; publish",
            })))
            stop.set()

    monkeypatch.setattr("el_ai.main.load_or_create_client_id", lambda _path: "bridge-client")
    monkeypatch.setattr("el_ai.main._build_hub_client", lambda _settings, _client_id: FakeHub())
    monkeypatch.setattr("el_ai.main.TelegramBridgeClient", lambda *_args, **_kwargs: object())
    monkeypatch.setattr("el_ai.main.TelegramBridgeWorker", FakeBridgeWorker)

    asyncio.run(_run_cloudflare_bridge(settings))

    assert len(replies) == 1
    assert "پیش‌نمایش گراف وظایف ذخیره شد" in replies[0]
    plans = TaskPlanStore(tmp_path / "task-plans.json")
    loaded = plans.load()
    assert len(loaded) == 1
    assert loaded[0].telegram_user_id == 123
    assert loaded[0].task_type == "demo.echo"
    assert [step.description for step in loaded[0].steps] == ["prepare", "publish"]

def test_cloudflare_bridge_runs_dependency_plan_scheduler_without_telegram_watches(tmp_path, monkeypatch):
    settings = Settings(
        telegram_bot_token=None,
        owner_ids=frozenset({123}),
        telegram_transport="cloudflare_bridge",
        telegram_bridge_url="https://bridge.example.test",
        telegram_bridge_shared_secret="x" * 40,
        hub_api_base_url="https://hub.example.test",
        hub_integration_enabled=True,
        state_dir=tmp_path,
    )
    scheduler_started = asyncio.Event()
    calls = []

    class FakeHub:
        async def close(self):
            return None

    class FakeBridgeWorker:
        def __init__(self, _bridge, _handler):
            pass

        async def run(self, stop):
            await asyncio.wait_for(scheduler_started.wait(), timeout=1)
            stop.set()

    async def fake_advance(hub, plans, watches, owner_ids):
        calls.append((hub, plans, watches, owner_ids))
        scheduler_started.set()
        return ()

    monkeypatch.setattr("el_ai.main.load_or_create_client_id", lambda _path: "bridge-client")
    fake_hub = FakeHub()
    monkeypatch.setattr("el_ai.main._build_hub_client", lambda _settings, _client_id: fake_hub)
    monkeypatch.setattr("el_ai.main.TelegramBridgeClient", lambda *_args, **_kwargs: object())
    monkeypatch.setattr("el_ai.main.TelegramBridgeWorker", FakeBridgeWorker)
    monkeypatch.setattr("el_ai.main.advance_ready_plan_steps", fake_advance)

    asyncio.run(_run_cloudflare_bridge(settings))

    assert len(calls) == 1
    assert calls[0][0] is fake_hub
    assert isinstance(calls[0][1], TaskPlanStore)
    assert calls[0][1]._path == tmp_path / "task-plans.json"
    assert calls[0][2] is None
    assert calls[0][3] == frozenset({123})

def test_doctor_command_is_read_only_and_available_without_hub_opt_in(monkeypatch):
    from el_ai import doctor

    report = {
        "ready": True,
        "mode": "read_only_offline",
        "network_requests": 0,
        "filesystem_writes": 0,
        "secrets_displayed": False,
        "checks": [],
    }
    monkeypatch.setattr(doctor, "collect_report", lambda: report)
    monkeypatch.setattr(doctor, "render_text", lambda value: "EL_AI preflight report")

    response = asyncio.run(_owner_hub_command(
        "/doctor",
        telegram_user_id=123,
        update_id=1,
        hub=None,
        settings=_settings(enabled=False),
    ))

    assert response == "EL_AI preflight report"
    assert "/doctor" in OWNER_HUB_COMMANDS
    assert "/doctor" in BRIDGE_OWNER_COMMANDS
    assert any(item["command"] == "doctor" for item in OWNER_BOT_COMMANDS)
    assert report["network_requests"] == 0
    assert report["filesystem_writes"] == 0
    assert report["secrets_displayed"] is False


def test_owner_wide_plan_kill_switch_pauses_and_resumes_without_hub_access(tmp_path):
    plans = TaskPlanStore(tmp_path / "task-plans.json")
    first = plans.create(123, "demo.echo", ["collect", "publish"], now=100)
    second = plans.create(123, "demo.echo", ["inspect", "release"], now=101)
    foreign = plans.create(456, "demo.echo", ["foreign", "plan"], now=102)

    paused = asyncio.run(_owner_hub_command(
        "/taskplanspauseall CONFIRM",
        telegram_user_id=123,
        update_id=950,
        hub=None,
        settings=_settings(enabled=False),
        task_plans=plans,
    ))
    assert "کلید توقف طرح‌ها فعال شد" in paused
    assert plans.get_for_user(first.plan_id, 123, now=103).paused is True
    assert plans.get_for_user(second.plan_id, 123, now=103).paused is True
    assert plans.get_for_user(foreign.plan_id, 456, now=103).paused is False

    missing_confirmation = asyncio.run(_owner_hub_command(
        "/taskplansresumeall",
        telegram_user_id=123,
        update_id=951,
        hub=None,
        settings=_settings(enabled=False),
        task_plans=plans,
    ))
    assert "CONFIRM" in missing_confirmation
    assert plans.get_for_user(first.plan_id, 123, now=104).paused is True

    resumed = asyncio.run(_owner_hub_command(
        "/taskplansresumeall CONFIRM",
        telegram_user_id=123,
        update_id=952,
        hub=None,
        settings=_settings(enabled=False),
        task_plans=plans,
    ))
    assert "کلید توقف غیرفعال شد" in resumed
    assert plans.get_for_user(first.plan_id, 123, now=105).paused is False
    assert plans.get_for_user(second.plan_id, 123, now=105).paused is False
    assert plans.get_for_user(foreign.plan_id, 456, now=105).paused is False


def test_owner_wide_plan_kill_switch_commands_are_owner_menu_only():
    commands = {item["command"] for item in OWNER_BOT_COMMANDS}
    assert {"taskplanspauseall", "taskplansresumeall"} <= commands
    assert {"/taskplanspauseall", "/taskplansresumeall"} <= OWNER_HUB_COMMANDS
    assert {"/taskplanspauseall", "/taskplansresumeall"} <= BRIDGE_OWNER_COMMANDS

def test_task_plan_evidence_command_is_owner_scoped_and_read_only(tmp_path):
    plan_store = TaskPlanStore(tmp_path / "task-plans.json")
    plan = plan_store.create(123, "demo.echo", ["first", "second"], now=int(time.time()))
    task_ids = [
        "12345678-1234-4234-8234-123456789abc",
        "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa",
    ]
    for index, task_id in enumerate(task_ids):
        plan_store.mark_submitted(plan.plan_id, 123, index, task_id)

    class FakeHub:
        def __init__(self):
            self.task_reads = []
            self.result_reads = []
            self.mutations = 0

        async def get_task(self, telegram_user_id, task_id):
            assert telegram_user_id == 123
            self.task_reads.append(task_id)
            return {"status": "succeeded"}

        async def get_task_result(self, telegram_user_id, task_id):
            assert telegram_user_id == 123
            self.result_reads.append(task_id)
            return {
                "result": {"message": "private result must not appear in evaluation"},
                "error_code": None,
                "attempt_count": 1,
                "finished_at": "2026-11-24T10:00:01+00:00",
            }

        async def create_task(self, *_args, **_kwargs):
            self.mutations += 1
            raise AssertionError("Evaluation must never submit tasks")

        async def cancel_task(self, *_args, **_kwargs):
            self.mutations += 1
            raise AssertionError("Evaluation must never cancel tasks")

    hub = FakeHub()
    rendered = asyncio.run(_owner_hub_command(
        f"/taskplanevaluate {plan.plan_id}",
        telegram_user_id=123,
        update_id=900,
        hub=hub,
        settings=_settings(enabled=True),
        task_plans=plan_store,
    ))
    report = json.loads(rendered)

    assert report["status"] == "evidence_complete"
    assert report["read_only"] is True
    assert report["automatic_correction"] is False
    assert report["evidence_available"] == 2
    assert hub.task_reads == task_ids
    assert hub.result_reads == task_ids
    assert hub.mutations == 0
    assert "private result must not appear" not in rendered
    assert "/taskplanevaluate" in OWNER_HUB_COMMANDS
    assert "taskplanevaluate" in {item["command"] for item in OWNER_BOT_COMMANDS}


def test_task_plan_evidence_command_rejects_missing_or_foreign_plan(tmp_path):
    store = TaskPlanStore(tmp_path / "task-plans.json")
    plan = store.create(123, "demo.echo", ["first", "second"], now=100)

    class FakeHub:
        async def get_task(self, *_args):
            raise AssertionError("No Hub request should occur for a foreign plan")

    foreign = asyncio.run(_owner_hub_command(
        f"/taskplanevaluate {plan.plan_id}",
        telegram_user_id=456,
        update_id=901,
        hub=FakeHub(),
        settings=_settings(enabled=True),
        task_plans=store,
    ))
    assert "طرح پیدا نشد" in foreign

    malformed = asyncio.run(_owner_hub_command(
        "/taskplanevaluate not-a-uuid",
        telegram_user_id=123,
        update_id=902,
        hub=FakeHub(),
        settings=_settings(enabled=True),
        task_plans=store,
    ))
    assert "شناسه طرح نامعتبر" in malformed





def _agent_plan_contract_v1():
    return {
        "contract_version": "telegram_agent_plan.v1",
        "planning_status": "ready_for_review",
        "evaluation_scope": "planning_only",
        "goal_satisfaction": "not_evaluated",
        "goal": "Create a bounded review proposal",
        "intent": "Plan only",
        "scope": "",
        "assumptions": [],
        "constraints": ["No execution"],
        "dependencies": [],
        "required_capabilities": ["file.read"],
        "capability_availability": "not_assessed",
        "authorization_checked": False,
        "estimated_complexity": "low",
        "missing_information": [],
        "clarification_questions": [],
        "research_required": False,
        "research_questions": [],
        "risk_class": "low",
        "risk_class_is_authoritative": False,
        "acceptance_criteria": [
            {"criterion_id": "ac_001", "statement": "Inputs are bounded"},
            {"criterion_id": "ac_002", "statement": "Steps have verification"},
        ],
        "verification_steps": ["Check input bounds", "Review verification coverage"],
        "steps": [
            {
                "step_id": "prepare",
                "description": "Prepare bounded inputs",
                "depends_on": [],
                "required_capabilities": ["file.read"],
                "verifies_criteria": ["ac_001"],
                "verification": "Check input bounds",
            },
            {
                "step_id": "review",
                "description": "Review step coverage",
                "depends_on": ["prepare"],
                "required_capabilities": [],
                "verifies_criteria": ["ac_002"],
                "verification": "Review verification coverage",
            },
        ],
        "execution_ready": False,
        "execution_started": False,
        "tools_executed": False,
        "tasks_created": 0,
    }


def test_ai_agent_plan_consumes_versioned_contract_without_executing_or_claiming_success(tmp_path):
    from el_ai.telegram.task_plan import TaskPlanStore

    store = TaskPlanStore(tmp_path / "agent-contract-plans.json")
    contract = _agent_plan_contract_v1()

    class FakeHub:
        async def preview_agent_plan(self, telegram_user_id, goal, *, provider_mode):
            assert telegram_user_id == 123
            assert goal == "Create a bounded review proposal"
            assert provider_mode == "local"
            return {
                "provider_mode": "local",
                "provider": "local-test",
                "steps": [
                    {"description": item["description"][:400]}
                    for item in contract["steps"]
                ],
                "plan_contract": contract,
                "execution_started": False,
                "tasks_created": 0,
            }

        async def create_task(self, *_args, **_kwargs):
            raise AssertionError("Plan preview must never create Hub tasks")

    response = asyncio.run(_owner_hub_command(
        "/agentplan demo.build | Create a bounded review proposal",
        telegram_user_id=123,
        update_id=133,
        hub=FakeHub(),
        settings=_settings(enabled=True),
        task_plans=store,
    ))

    plan_id = response.split("شناسه طرح: ", 1)[1].splitlines()[0]
    plan = store.get_for_user(plan_id, 123)
    assert plan is not None
    assert plan.contract_version == "telegram_agent_plan.v1"
    assert plan.evaluation_scope == "planning_only"
    assert plan.goal_satisfaction == "not_evaluated"
    assert plan.authorization_checked is False
    assert [item.criterion_id for item in plan.acceptance_criteria] == ["ac_001", "ac_002"]
    assert [step.verifies_criteria for step in plan.steps] == [("ac_001",), ("ac_002",)]
    assert plan.submitted_count == 0
    assert "telegram_agent_plan.v1" in response
    assert "هنوز ارزیابی نشده‌اند" in response
    assert "Inputs are bounded" in response
    assert "Steps have verification" in response
    assert "Review verification coverage" in response
    assert "به‌معنای موفقیت آن نیست" in response
    assert "هیچ وظیفه‌ای ایجاد یا اجرا نشده است" in response
    assert "/taskplanrun " + plan_id in response
    assert "Create a bounded review proposal" not in (tmp_path / "agent-contract-plans.json").read_text(encoding="utf-8")


def test_ai_agent_plan_rejects_mismatched_legacy_steps_and_contract_without_saving(tmp_path):
    from el_ai.telegram.task_plan import TaskPlanStore

    store = TaskPlanStore(tmp_path / "agent-contract-mismatch.json")
    contract = _agent_plan_contract_v1()

    class FakeHub:
        async def preview_agent_plan(self, *_args, **_kwargs):
            return {
                "provider_mode": "local",
                "provider": "local-test",
                "steps": [
                    {"description": "A different first step"},
                    {"description": contract["steps"][1]["description"]},
                ],
                "plan_contract": contract,
                "execution_started": False,
                "tasks_created": 0,
            }

    response = asyncio.run(_owner_hub_command(
        "/agentplan demo.build | Create a bounded review proposal",
        telegram_user_id=123,
        update_id=134,
        hub=FakeHub(),
        settings=_settings(enabled=True),
        task_plans=store,
    ))

    assert "مطابقت ندارند" in response
    assert store.list_for_user(123) == ()


@pytest.mark.parametrize("planning_status", ["needs_clarification", "needs_research"])
def test_agent_plan_requires_clarification_or_research_before_any_task_dispatch(
    tmp_path, planning_status
):
    store = TaskPlanStore(tmp_path / f"plan-{planning_status}.json")
    contract = _agent_plan_contract_v1()
    contract["planning_status"] = planning_status
    if planning_status == "needs_research":
        contract["missing_information"] = []
        contract["clarification_questions"] = []
        contract["research_required"] = True
        contract["research_questions"] = ["Review the target environment requirements"]
    else:
        contract["missing_information"] = ["The target environment is unknown"]
        contract["clarification_questions"] = ["Which target environment should be used?"]
        contract["research_required"] = False
        contract["research_questions"] = []
    contract["research_questions"] = (
        ["Review the target environment requirements"]
        if planning_status == "needs_research" else []
    )

    class FakeHub:
        def __init__(self):
            self.created = []

        async def preview_agent_plan(self, telegram_user_id, goal, *, provider_mode):
            assert telegram_user_id == 123
            return {
                "provider_mode": "local",
                "provider": "local-test",
                "steps": [
                    {"description": item["description"]}
                    for item in contract["steps"]
                ],
                "plan_contract": contract,
                "execution_started": False,
                "tasks_created": 0,
            }

        async def create_task(self, *args, **kwargs):
            self.created.append((args, kwargs))
            return {"task_id": "12345678-1234-4234-8234-123456789abc", "status": "queued"}

    hub = FakeHub()
    preview = asyncio.run(_owner_hub_command(
        "/agentplan demo.build | Prepare a review proposal",
        telegram_user_id=123,
        update_id=135 if planning_status == "needs_clarification" else 136,
        hub=hub,
        settings=_settings(enabled=True),
        task_plans=store,
    ))
    plan_id = preview.split("شناسه طرح: ", 1)[1].splitlines()[0]
    assert planning_status in preview
    assert "برای بررسی و شروع صریح مراحل: /taskplanrun" not in preview
    assert "قابل اجرا نیست" in preview

    if planning_status == "needs_research":
        assert "Review the target environment requirements" in preview
        assert "Which target environment should be used?" not in preview
    else:
        assert "Which target environment should be used?" in preview
        assert "The target environment is unknown" in preview

    blocked = asyncio.run(_owner_hub_command(
        f"/taskplanrun {plan_id}",
        telegram_user_id=123,
        update_id=137 if planning_status == "needs_clarification" else 138,
        hub=hub,
        settings=_settings(enabled=True),
        task_plans=store,
    ))
    assert "این طرح هنوز آمادهٔ اجرا نیست" in blocked
    assert hub.created == []
    persisted = store.get_for_user(plan_id, 123)
    assert persisted is not None
    assert persisted.planning_status == planning_status
    assert persisted.submitted_count == 0


def test_main_business_dispatch_keeps_customer_event_separate_from_regular_messages(tmp_path):
    store = BusinessConnectionStore(tmp_path / "business-connections.json")
    processor = BusinessEventProcessor(store, frozenset({123}))

    regular = parse_telegram_update({
        "update_id": 10,
        "message": {
            "chat": {"id": 456, "type": "private"},
            "from": {"id": 456},
            "text": "regular message",
        },
    })
    assert _process_business_update(regular, processor) is None

    connection = parse_telegram_update({
        "update_id": 11,
        "business_connection": {
            "id": "business-123",
            "user": {"id": 123},
            "user_chat_id": 123,
            "date": 1_800_000_000,
            "is_enabled": True,
            "rights": {"can_read_messages": True, "can_reply": True},
        },
    })
    connection_result = _process_business_update(connection, processor)
    assert connection_result.status == "connection_enabled"

    customer = parse_telegram_update({
        "update_id": 12,
        "business_message": {
            "business_connection_id": "business-123",
            "message_id": 77,
            "date": 1_800_000_010,
            "chat": {"id": 456, "type": "private"},
            "from": {"id": 456, "is_bot": False},
            "is_from_business_account": False,
            "text": "Business customer message",
        },
    })
    customer_result = _process_business_update(customer, processor)

    assert customer_result.status == "customer_context_resolved"
    assert customer_result.actor.actor_type == "business_customer"
    assert customer_result.actor.capabilities == ()



def test_polling_prefers_valid_telegram_retry_after_and_keeps_bounded_fallback():
    assert _telegram_retry_delay(
        TelegramAPIError(
            "rate limited",
            retry_after_seconds=13,
            definitely_not_sent=True,
        ),
        4,
    ) == 13
    assert _telegram_retry_delay(TelegramAPIError("temporary failure"), 4) == 4



def test_private_note_commands_use_hub_and_update_idempotency():
    calls = []

    class FakeHub:
        async def create_memory(self, telegram_user_id, **payload):
            calls.append(("create", telegram_user_id, payload))
            return {
                "memory_id": "12345678-1234-4234-8234-123456789abc",
                "category": payload["category"],
                "created": True,
                "replayed": False,
            }

        async def list_memory(self, telegram_user_id, *, limit=20):
            calls.append(("list", telegram_user_id, limit))
            return {
                "entries": [
                    {
                        "memory_id": "12345678-1234-4234-8234-123456789abc",
                        "category": "work ai",
                        "content": "review architecture",
                    }
                ],
                "count": 1,
            }

    hub = FakeHub()
    created = asyncio.run(_owner_hub_command(
        "/note work ai | review architecture",
        telegram_user_id=123,
        update_id=501,
        hub=hub,
        settings=_settings(enabled=True),
    ))
    assert "یادداشت در حافظهٔ خصوصی Hub ذخیره شد" in created
    assert "12345678-1234-4234-8234-123456789abc" in created
    assert calls[0][0:2] == ("create", 123)
    assert calls[0][2]["category"] == "work ai"
    assert calls[0][2]["content"] == "review architecture"
    assert calls[0][2]["idempotency_key"] == "telegram-update-501"

    listed = asyncio.run(_owner_hub_command(
        "/notes 10",
        telegram_user_id=123,
        update_id=502,
        hub=hub,
        settings=_settings(enabled=True),
    ))
    assert "یادداشت‌های اخیر (1 مورد)" in listed
    assert "review architecture" in listed
    assert calls[-1] == ("list", 123, 10)


def test_private_note_commands_validate_inputs_and_handle_missing_scopes():
    from el_ai.integrations.hub import HubClientError

    class FakeHub:
        async def create_memory(self, *_args, **_kwargs):
            raise HubClientError("scope denied", status_code=403)

    invalid = asyncio.run(_owner_hub_command(
        "/note missing separator",
        telegram_user_id=123,
        update_id=503,
        hub=FakeHub(),
        settings=_settings(enabled=True),
    ))
    assert "روش استفاده" in invalid

    denied = asyncio.run(_owner_hub_command(
        "/note work | private note",
        telegram_user_id=123,
        update_id=504,
        hub=FakeHub(),
        settings=_settings(enabled=True),
    ))
    assert "memory:write" in denied

    assert {"/note", "/notes"} <= OWNER_HUB_COMMANDS
    assert {"note", "notes"} <= {item["command"] for item in OWNER_BOT_COMMANDS}


def test_personal_todo_commands_create_list_complete_and_cancel():
    calls = []
    todo_id = "12345678-1234-4234-8234-123456789abc"

    class FakeHub:
        async def create_todo(self, telegram_user_id, **payload):
            calls.append(("create", telegram_user_id, payload))
            return {
                "task_id": todo_id,
                "task_type": "personal.todo",
                "status": "queued",
                "description": payload["title"],
                "priority": payload["priority"],
                "created": True,
            }

        async def list_todos(self, telegram_user_id, *, limit=20, status="queued"):
            calls.append(("list", telegram_user_id, limit, status))
            return {
                "todos": [
                    {
                        "task_id": todo_id,
                        "status": "queued",
                        "description": "Review architecture",
                    }
                ],
                "count": 1,
            }

        async def complete_todo(self, telegram_user_id, requested_id):
            calls.append(("complete", telegram_user_id, requested_id))
            return {"todo": {"task_id": requested_id, "status": "succeeded"}, "changed": True}

        async def cancel_todo(self, telegram_user_id, requested_id):
            calls.append(("cancel", telegram_user_id, requested_id))
            return {"todo": {"task_id": requested_id, "status": "cancelled"}, "changed": True}

    hub = FakeHub()
    created = asyncio.run(_owner_hub_command(
        "/todo add high | Review architecture | 2026-12-01T18:00:00+04:00",
        telegram_user_id=123,
        update_id=8101,
        hub=hub,
        settings=_settings(enabled=True),
    ))
    assert "Todo در فهرست شخصی ثبت شد" in created
    assert todo_id in created
    assert calls[0] == (
        "create",
        123,
        {
            "title": "Review architecture",
            "priority": "high",
            "deadline_at": "2026-12-01T18:00:00+04:00",
            "idempotency_key": "telegram-update-8101",
        },
    )

    listed = asyncio.run(_owner_hub_command(
        "/todo list all",
        telegram_user_id=123,
        update_id=8102,
        hub=hub,
        settings=_settings(enabled=True),
    ))
    assert "Todoها (1 مورد)" in listed
    assert "Review architecture" in listed
    assert calls[-1] == ("list", 123, 50, None)

    completed = asyncio.run(_owner_hub_command(
        f"/todo done {todo_id}",
        telegram_user_id=123,
        update_id=8103,
        hub=hub,
        settings=_settings(enabled=True),
    ))
    assert "انجام شد" in completed
    assert calls[-1] == ("complete", 123, todo_id)

    cancelled = asyncio.run(_owner_hub_command(
        f"/todo cancel {todo_id}",
        telegram_user_id=123,
        update_id=8104,
        hub=hub,
        settings=_settings(enabled=True),
    ))
    assert "لغو شد" in cancelled
    assert calls[-1] == ("cancel", 123, todo_id)


def test_personal_todo_commands_validate_and_report_missing_scopes():
    from el_ai.integrations.hub import HubClientError

    calls = []

    class FakeHub:
        async def create_todo(self, *_args, **_kwargs):
            calls.append("create")
            raise HubClientError("missing create scope", status_code=403)

        async def complete_todo(self, *_args, **_kwargs):
            calls.append("complete")
            raise HubClientError("missing manage scope", status_code=403)

    hub = FakeHub()
    invalid = asyncio.run(_owner_hub_command(
        "/todo add priority | missing title",
        telegram_user_id=123,
        update_id=8105,
        hub=hub,
        settings=_settings(enabled=True),
    ))
    assert "اولویت نامعتبر" in invalid
    assert calls == []

    denied_create = asyncio.run(_owner_hub_command(
        "/todo add | private task",
        telegram_user_id=123,
        update_id=8106,
        hub=hub,
        settings=_settings(enabled=True),
    ))
    assert "tasks:create" in denied_create

    denied_complete = asyncio.run(_owner_hub_command(
        "/todo done 12345678-1234-4234-8234-123456789abc",
        telegram_user_id=123,
        update_id=8107,
        hub=hub,
        settings=_settings(enabled=True),
    ))
    assert "tasks:manage" in denied_complete

    assert "/todo" in OWNER_HUB_COMMANDS
    assert "/todo" not in BRIDGE_OWNER_COMMANDS
    assert "todo" in {item["command"] for item in OWNER_BOT_COMMANDS}


def test_pomodoro_scheduler_sends_one_durable_completion_notification(tmp_path):
    class FakeAPI:
        def __init__(self, stop):
            self.sent = []
            self.stop = stop

        async def send_message(self, chat_id, text):
            self.sent.append((chat_id, text))
            self.stop.set()
            return {"message_id": 777}

    state_path = tmp_path / "pomodoro.json"
    delivery = DeliveryStore(tmp_path / "delivery.sqlite3")
    delivery.initialize()
    pomodoro = PomodoroStore(state_path)
    pomodoro.load()
    now = int(time.time())
    session = pomodoro.start(123, 1, now=now - 120)
    stop = asyncio.Event()
    api = FakeAPI(stop)

    asyncio.run(
        _run_pomodoro_scheduler(
            api,
            delivery,
            pomodoro,
            stop,
            interval_seconds=1,
        )
    )

    assert len(api.sent) == 1
    assert api.sent[0][0] == 123
    assert "زمان تمرکز" in api.sent[0][1]
    persisted = PomodoroStore(state_path)
    completed = persisted.get_for_user(123, now=now)
    assert completed is not None
    assert completed.session_id == session.session_id
    assert completed.status == "completed"
    assert completed.notification_state == "sent"


def test_bookmark_habit_reminders_and_pomodoro_are_owner_only_commands():
    public_names = {item["command"] for item in PUBLIC_BOT_COMMANDS}
    owner_names = {item["command"] for item in OWNER_BOT_COMMANDS}
    assert "bookmark" not in public_names
    assert "habit" not in public_names
    assert "remind" not in public_names
    assert "reminders" not in public_names
    assert "pomodoro" not in public_names
    assert "bookmark" in owner_names
    assert "habit" in owner_names
    assert "remind" in owner_names
    assert "reminders" in owner_names
    assert "pomodoro" in owner_names


def test_reminder_scheduler_delivers_once_through_durable_outbox(tmp_path):
    class FakeAPI:
        def __init__(self, stop):
            self.sent = []
            self.stop = stop

        async def send_message(self, chat_id, text):
            self.sent.append((chat_id, text))
            self.stop.set()
            return {"message_id": 778}

    now = int(time.time())
    reminder_path = tmp_path / "reminders.json"
    reminder_store = ReminderStore(reminder_path)
    reminder = reminder_store.add(
        123,
        now - 1,
        "UTC",
        "یادآوری آزمون",
        now=now - 120,
    )
    delivery_store = DeliveryStore(tmp_path / "delivery.sqlite3")
    delivery_store.initialize()
    stop = asyncio.Event()
    api = FakeAPI(stop)

    asyncio.run(
        _run_reminder_scheduler(
            api,
            delivery_store,
            reminder_store,
            stop,
            interval_seconds=1,
        )
    )

    assert len(api.sent) == 1
    assert api.sent[0][0] == 123
    assert "یادآور شما" in api.sent[0][1]
    assert "یادآوری آزمون" in api.sent[0][1]
    persisted = ReminderStore(reminder_path)
    assert persisted.list_for_user(123)[0].reminder_id == reminder.reminder_id
    assert persisted.list_for_user(123)[0].status == "sent"



def test_game_commands_are_registered_in_public_and_owner_menus():
    public_names = {item["command"] for item in PUBLIC_BOT_COMMANDS}
    owner_names = {item["command"] for item in OWNER_BOT_COMMANDS}
    assert {"wordle", "trivia", "profile", "achievements", "leaderboard", "export"} <= public_names
    assert {"wordle", "trivia", "profile", "achievements", "leaderboard", "export", "analytics"} <= owner_names


def test_bridge_audio_and_voice_default_to_spatial_without_overriding_explicit_options():
    from el_ai.main import _bridge_audio_processing_caption

    assert _bridge_audio_processing_caption("track.m4a", "audio") == "/spatial"
    assert _bridge_audio_processing_caption("", "voice") == "/spatial"
    assert _bridge_audio_processing_caption("  /spatial 6 0.18 ", "audio") == "  /spatial 6 0.18 "
    assert _bridge_audio_processing_caption("/spatial hrtf 8 10", "voice") == "/spatial hrtf 8 10"
    assert _bridge_audio_processing_caption("/gray", "document") == "/gray"


@pytest.mark.parametrize("media_kind", ["document", "photo", "audio", "voice"])
def test_bridge_file_jobs_accept_only_explicit_supported_media_kinds(media_kind):
    from el_ai.main import _is_supported_bridge_media_kind

    assert _is_supported_bridge_media_kind(media_kind) is True


@pytest.mark.parametrize(
    "media_kind",
    [None, "", "video", "animation", "sticker", 1, True, [], {}],
)
def test_bridge_file_jobs_reject_unknown_or_malformed_media_kinds(media_kind):
    from el_ai.main import _is_supported_bridge_media_kind

    assert _is_supported_bridge_media_kind(media_kind) is False


def test_cloudflare_bridge_consumer_can_run_without_agent_or_hub_for_audio_jobs(
    tmp_path, monkeypatch
):
    settings = Settings(
        telegram_bot_token=None,
        owner_ids=frozenset({123}),
        telegram_transport="cloudflare_bridge",
        telegram_bridge_url="https://bridge.example.test",
        telegram_bridge_shared_secret="x" * 40,
        hub_integration_enabled=False,
        local_agent_control_enabled=False,
        state_dir=tmp_path,
    )
    started = []

    class FakeBridgeWorker:
        def __init__(self, _bridge, handler):
            self.handler = handler

        async def run(self, stop):
            started.append(self.handler)
            stop.set()

    monkeypatch.setattr("el_ai.main.TelegramBridgeClient", lambda *_args, **_kwargs: object())
    monkeypatch.setattr("el_ai.main.TelegramBridgeWorker", FakeBridgeWorker)

    asyncio.run(_run_cloudflare_bridge(settings))

    assert len(started) == 1


def test_cloudflare_bridge_passes_selected_audio_profiles_to_processor(tmp_path, monkeypatch):
    from types import SimpleNamespace

    settings = Settings(
        telegram_bot_token=None,
        owner_ids=frozenset({123}),
        telegram_transport="cloudflare_bridge",
        telegram_bridge_url="https://bridge.example.test",
        telegram_bridge_shared_secret="x" * 40,
        hub_integration_enabled=False,
        local_agent_control_enabled=False,
        state_dir=tmp_path,
    )
    processor_calls = []
    deliveries = []
    results = []

    class FakeBridge:
        async def download_file(self, _job):
            return b"ID3bounded-audio-fixture"

        async def deliver_document(self, _job, document, **kwargs):
            deliveries.append((document, kwargs))
            return True

    bridge = FakeBridge()

    def fake_processor(payload, **kwargs):
        processor_calls.append((payload, kwargs))
        profile = kwargs["effect_profile"]
        return SimpleNamespace(
            document=b"RIFF\\x24\\x00\\x00\\x00WAVE",
            filename="spatial-" + profile + "-1.wav",
            caption="selected " + profile,
            message=None,
        )

    class FakeBridgeWorker:
        def __init__(self, _bridge, handler):
            self.handler = handler

        async def run(self, stop):
            for profile in ("3d", "8d"):
                results.append(await self.handler(_bridge_job({
                    "command": "file",
                    "file_id": "private-telegram-file",
                    "file_size": 1024,
                    "caption": "/spatial 4 0.1",
                    "media_kind": "audio",
                    "effect_profile": profile,
                })))
            stop.set()

    monkeypatch.setattr("el_ai.main.TelegramBridgeClient", lambda *_args, **_kwargs: bridge)
    monkeypatch.setattr("el_ai.main.TelegramBridgeWorker", FakeBridgeWorker)
    monkeypatch.setattr("el_ai.main.process_attachment_bytes", fake_processor)

    asyncio.run(_run_cloudflare_bridge(settings))

    assert [call[1]["effect_profile"] for call in processor_calls] == ["3d", "8d"]
    assert [call[1]["caption"] for call in processor_calls] == ["/spatial", "/spatial"]
    assert len(deliveries) == 2
    assert [item[1]["filename"] for item in deliveries] == [
        "spatial-3d-1.wav",
        "spatial-8d-1.wav",
    ]
    assert all("موفقیت" in result for result in results)


def test_cloudflare_bridge_rejects_malformed_audio_profile_before_download(tmp_path, monkeypatch):
    settings = Settings(
        telegram_bot_token=None,
        owner_ids=frozenset({123}),
        telegram_transport="cloudflare_bridge",
        telegram_bridge_url="https://bridge.example.test",
        telegram_bridge_shared_secret="x" * 40,
        hub_integration_enabled=False,
        local_agent_control_enabled=False,
        state_dir=tmp_path,
    )
    downloads = []
    processing = []
    results = []

    class FakeBridge:
        async def download_file(self, _job):
            downloads.append(True)
            return b"ID3bounded-audio-fixture"

    class FakeBridgeWorker:
        def __init__(self, _bridge, handler):
            self.handler = handler

        async def run(self, stop):
            results.append(await self.handler(_bridge_job({
                "command": "file",
                "file_id": "private-telegram-file",
                "file_size": 1024,
                "caption": "/spatial",
                "media_kind": "audio",
                "effect_profile": ["3d"],
            })))
            stop.set()

    monkeypatch.setattr("el_ai.main.TelegramBridgeClient", lambda *_args, **_kwargs: FakeBridge())
    monkeypatch.setattr("el_ai.main.TelegramBridgeWorker", FakeBridgeWorker)
    monkeypatch.setattr("el_ai.main.process_attachment_bytes", lambda *_args, **_kwargs: processing.append(True))

    asyncio.run(_run_cloudflare_bridge(settings))

    assert downloads == []
    assert processing == []
    assert len(results) == 1
    assert "معتبر" in results[0]


def test_owner_session_command_is_private_and_requires_explicit_consent(tmp_path):
    access = AccessController(frozenset({123}), public_enabled=True, rate_limit=20)
    store = _conversation_store(tmp_path / "sessions.json")

    denied = _owner_session_command(store, access, 456, "/session enable")
    assert "فقط برای مالک" in denied
    assert store.get(456) is None

    enabled = _owner_session_command(store, access, 123, "/session enable")
    assert "فعال شد" in enabled
    assert store.get(123) is not None


def test_site_exchange_history_is_owner_only_and_store_opt_in_gated(tmp_path):
    access = AccessController(frozenset({123}), public_enabled=True, rate_limit=20)
    store = _conversation_store(tmp_path / "sessions.json")

    _record_site_exchange(
        store,
        access,
        telegram_user_id=456,
        update_id=1,
        user_text="public message",
        assistant_text="public answer",
    )
    assert store.get(456) is None

    _record_site_exchange(
        store,
        access,
        telegram_user_id=123,
        update_id=2,
        user_text="owner message",
        assistant_text="owner answer",
    )
    assert store.get(123) is None

    store.enable(123)
    _record_site_exchange(
        store,
        access,
        telegram_user_id=123,
        update_id=3,
        user_text="owner message",
        assistant_text="owner answer",
    )
    state = store.get(123)
    assert len(state.sessions[0].turns) == 2
    assert state.sessions[0].turns[0].content == "owner message"


def _valid_intent_preview_response(provider_mode="local"):
    return {
        "provider_mode": provider_mode,
        "provider": "ollama",
        "model": "local-model",
        "steps": [
            {"description": "ساخت ساختار ذخیره‌سازی"},
            {"description": "آزمون بازیابی یادداشت"},
        ],
        "plan_contract": {
            "contract_version": "telegram_agent_plan.v1",
            "planning_status": "ready_for_review",
            "evaluation_scope": "planning_only",
            "goal_satisfaction": "not_evaluated",
            "goal": "ساخت یک سامانهٔ مدیریت یادداشت",
            "intent": "طراحی و پیاده‌سازی یک سامانهٔ ساده و قابل‌آزمایش",
            "scope": "نسخهٔ محلی با ذخیره‌سازی محدود",
            "assumptions": ["کاربر مالک داده‌ها است"],
            "constraints": ["بدون سرویس پولی"],
            "dependencies": ["Python"],
            "required_capabilities": ["file.read", "file.write"],
            "capability_availability": "not_assessed",
            "authorization_checked": False,
            "estimated_complexity": "moderate",
            "missing_information": [],
            "clarification_questions": [],
            "research_required": False,
            "research_questions": [],
            "risk_class": "low",
            "risk_class_is_authoritative": False,
            "acceptance_criteria": [
                {"criterion_id": "ac_001", "statement": "یادداشت‌ها ذخیره شوند"},
                {"criterion_id": "ac_002", "statement": "آزمون بازیابی موفق باشد"},
            ],
            "verification_steps": ["ذخیره و بازیابی یک یادداشت"],
            "steps": [
                {
                    "step_id": "prepare",
                    "description": "ساخت ساختار ذخیره‌سازی",
                    "depends_on": [],
                    "required_capabilities": ["file.write"],
                    "verifies_criteria": ["ac_001"],
                    "verification": "بررسی فایل ذخیره‌شده",
                },
                {
                    "step_id": "verify",
                    "description": "آزمون بازیابی یادداشت",
                    "depends_on": ["prepare"],
                    "required_capabilities": ["file.read"],
                    "verifies_criteria": ["ac_002"],
                    "verification": "مقایسهٔ متن بازیابی‌شده",
                },
            ],
            "execution_ready": False,
            "execution_started": False,
            "tools_executed": False,
            "tasks_created": 0,
        },
        "execution_started": False,
        "tasks_created": 0,
    }


def _valid_goal_analysis_response():
    return {
        "contract_version": "telegram_goal_analysis.v1",
        "analysis": {
            "complexity": "low",
            "complexity_score": 18,
            "research_required": False,
            "tool_use_required": True,
            "clarification_recommended": False,
            "information_gaps": [],
            "reason_codes": ["action_or_capability_signal"],
            "model_requirements": {
                "modalities": ["text"],
                "tool_catalog_needed": True,
                "provider_selection_needed": True,
            },
            "analysis_source": "deterministic_heuristic",
            "authorization_checked": False,
            "execution_started": False,
        },
        "planning_only": True,
        "execution_started": False,
        "tools_executed": False,
        "permissions_changed": False,
    }


def test_intent_command_uses_owner_hub_preview_without_persisting_or_executing(tmp_path):
    store = TaskPlanStore(tmp_path / "agent-plans.json")
    calls = []

    class FakeHub:
        async def analyze_goal(self, telegram_user_id, goal):
            calls.append(("preflight", telegram_user_id, goal))
            return _valid_goal_analysis_response()

        async def preview_agent_plan(self, telegram_user_id, goal, *, provider_mode):
            calls.append(("plan", telegram_user_id, goal, provider_mode))
            return _valid_intent_preview_response(provider_mode)

        async def create_task(self, *_args, **_kwargs):
            raise AssertionError("Intent preview must never create Hub tasks")

        async def create_persisted_agent_plan(self, *_args, **_kwargs):
            raise AssertionError("Intent preview must remain ephemeral")

    rendered = asyncio.run(_owner_hub_command(
        "/intent هدفم ساخت یک ابزار مدیریت یادداشت است",
        telegram_user_id=123,
        update_id=140,
        hub=FakeHub(),
        settings=_settings(enabled=True),
        task_plans=store,
    ))

    assert calls == [("preflight", 123, "هدفم ساخت یک ابزار مدیریت یادداشت است"), ("plan", 123, "هدفم ساخت یک ابزار مدیریت یادداشت است", "local")]
    assert "پیش‌بررسی قطعی هدف" in rendered
    assert "قصد درک‌شده:" in rendered
    assert "محدودیت‌ها:" in rendered
    assert "هیچ Task یا ابزاری اجرا نشده است" in rendered
    assert store.list_for_user(123) == ()
    assert "/intent" in OWNER_HUB_COMMANDS
    assert any(item["command"] == "intent" for item in OWNER_BOT_COMMANDS)
    assert "/intent" not in BRIDGE_OWNER_COMMANDS


def test_intent_command_requires_explicit_remote_mode_and_warns_about_cost(tmp_path):
    calls = []

    class FakeHub:
        async def analyze_goal(self, telegram_user_id, goal):
            calls.append(("preflight", telegram_user_id, goal))
            return _valid_goal_analysis_response()

        async def preview_agent_plan(self, telegram_user_id, goal, *, provider_mode):
            calls.append(("plan", telegram_user_id, goal, provider_mode))
            return _valid_intent_preview_response(provider_mode)

    rendered = asyncio.run(_owner_hub_command(
        "/intent remote ساخت یک ابزار",
        telegram_user_id=123,
        update_id=141,
        hub=FakeHub(),
        settings=_settings(enabled=True),
        task_plans=TaskPlanStore(tmp_path / "agent-plans.json"),
    ))

    assert calls == [("preflight", 123, "ساخت یک ابزار"), ("plan", 123, "ساخت یک ابزار", "remote")]
    assert "پیش‌بررسی قطعی هدف" in rendered
    assert "حالت remote انتخاب شده است" in rendered
    assert "ممکن است هزینهٔ ارائه‌دهنده اعمال شود" in rendered


def test_intent_command_rejects_oversized_goal_before_provider_call(tmp_path):
    calls = []

    class FakeHub:
        async def preview_agent_plan(self, *_args, **_kwargs):
            calls.append(True)
            raise AssertionError("Oversized intent must be rejected before provider use")

    rendered = asyncio.run(_owner_hub_command(
        "/intent " + ("x" * 1_001),
        telegram_user_id=123,
        update_id=142,
        hub=FakeHub(),
        settings=_settings(enabled=True),
        task_plans=TaskPlanStore(tmp_path / "agent-plans.json"),
    ))

    assert "حداکثر ۱۰۰۰ نویسه" in rendered
    assert calls == []


def test_owner_context_command_uses_private_hub_and_never_bridge_allowlist():
    from el_ai.main import BRIDGE_OWNER_COMMANDS, OWNER_HUB_COMMANDS

    assert "/context" in OWNER_HUB_COMMANDS
    assert "/context" not in BRIDGE_OWNER_COMMANDS



def test_owner_context_command_retrieves_only_the_current_query_without_side_effects():
    calls = []

    class FakeHub:
        async def assemble_context(self, telegram_user_id, query):
            calls.append((telegram_user_id, query))
            return {
                "context_enabled": True,
                "passages": [{
                    "kind": "memory",
                    "reference": "memory://entries/12345678-1234-4234-8234-123456789abc",
                    "trust_classification": "owner_authored_unverified",
                    "memory_type": "semantic",
                    "provenance": "telegram-owner-authored",
                    "verification_status": "user_authored",
                    "content": "یادداشت خصوصی برای بازیابی",
                    "content_is_untrusted_data": True,
                    "instruction_authority": "none",
                    "tool_authorization": "none",
                    "side_effect_authorization": "none",
                }],
                "passage_count": 1,
                "retrieval_method": "sqlite_fts5",
                "context_char_count": 250,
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

        async def create_task(self, *_args, **_kwargs):
            raise AssertionError("Context retrieval must never create a task")

        async def invoke_tool(self, *_args, **_kwargs):
            raise AssertionError("Context retrieval must never invoke tools")

    rendered = asyncio.run(_owner_hub_command(
        "/context پروژهٔ یادداشت‌ها",
        telegram_user_id=123,
        update_id=150,
        hub=FakeHub(),
        settings=_settings(enabled=True),
    ))

    assert calls == [(123, "پروژهٔ یادداشت‌ها")]
    assert "یادداشت خصوصی برای بازیابی" in rendered
    assert "RAW_CONTEXT_BLOCK_MUST_NOT_BE_RENDERED" not in rendered
    assert "هیچ ابزار یا وظیفه‌ای اجرا نشده است" in rendered


def test_owner_context_command_explains_the_independent_scope_without_leaking_error():
    class FakeHub:
        async def assemble_context(self, *_args, **_kwargs):
            raise HubClientError("private endpoint diagnostic", status_code=403)

    rendered = asyncio.run(_owner_hub_command(
        "/context پروژهٔ من",
        telegram_user_id=123,
        update_id=151,
        hub=FakeHub(),
        settings=_settings(enabled=True),
    ))

    assert "context:assemble" in rendered
    assert "private endpoint diagnostic" not in rendered


def test_owner_context_command_rejects_oversized_query_before_hub_call():
    class FakeHub:
        async def assemble_context(self, *_args, **_kwargs):
            raise AssertionError("Oversized query must be rejected before HUB")

    rendered = asyncio.run(_owner_hub_command(
        "/context " + ("x" * 201),
        telegram_user_id=123,
        update_id=152,
        hub=FakeHub(),
        settings=_settings(enabled=True),
    ))
    assert "حداکثر ۲۰۰ نویسه" in rendered



def test_owner_criterion_review_commands_are_local_owner_only_and_not_bridge_commands():
    from el_ai.main import BRIDGE_OWNER_COMMANDS, OWNER_HUB_COMMANDS, OWNER_BOT_COMMANDS

    assert {"/taskplanaccept", "/taskplanreject"} <= OWNER_HUB_COMMANDS
    assert {"/taskplanaccept", "/taskplanreject"}.isdisjoint(BRIDGE_OWNER_COMMANDS)
    assert {"taskplanaccept", "taskplanreject"} <= {
        item["command"] for item in OWNER_BOT_COMMANDS
    }


def test_taskplanaccept_requires_criterion_execution_evidence_and_keeps_goal_unevaluated(tmp_path):
    store = TaskPlanStore(tmp_path / "owner-criterion-review.json")
    plan = store.create_from_contract(
        123, "demo.build", _agent_plan_contract_v1(), now=int(time.time())
    )
    store.mark_submitted(plan.plan_id, 123, 0, "12345678-1234-4234-8234-123456789abc")
    store.mark_submitted(plan.plan_id, 123, 1, "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa")

    class FakeHub:
        async def get_task(self, _owner, task_id):
            if task_id == "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa":
                return {"status": "failed"}
            return {"status": "succeeded"}

        async def get_task_result(self, _owner, task_id):
            if task_id == "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa":
                raise AssertionError("Failed task must not be queried for a success result")
            return {
                "result": {"ok": True},
                "error_code": None,
                "attempt_count": 1,
                "finished_at": "2026-12-07T10:00:00+00:00",
            }

    hub = FakeHub()
    accepted = asyncio.run(_owner_hub_command(
        f"/taskplanaccept {plan.plan_id} ac_001 I reviewed the completed output.",
        telegram_user_id=123,
        update_id=920,
        hub=hub,
        settings=_settings(enabled=True),
        task_plans=store,
    ))
    assert "پذیرفته شد" in accepted

    rejected = asyncio.run(_owner_hub_command(
        f"/taskplanreject {plan.plan_id} ac_002 The required step failed.",
        telegram_user_id=123,
        update_id=921,
        hub=hub,
        settings=_settings(enabled=True),
        task_plans=store,
    ))
    assert "رد شد" in rejected

    current = store.get_for_user(plan.plan_id, 123, now=102)
    assert current is not None
    assert [item.decision for item in current.criterion_reviews] == ["accepted", "rejected"]

    evaluation = asyncio.run(_owner_hub_command(
        f"/taskplanevaluate {plan.plan_id}",
        telegram_user_id=123,
        update_id=922,
        hub=hub,
        settings=_settings(enabled=True),
        task_plans=store,
    ))
    report = json.loads(evaluation)
    assert report["owner_acceptance_status"] == "rejected_by_owner"
    assert report["goal_satisfaction"] == "not_evaluated"
    assert report["acceptance_criteria_evaluation"] == "execution_coverage_only"


def test_taskplanaccept_does_not_record_acceptance_without_terminal_evidence(tmp_path):
    store = TaskPlanStore(tmp_path / "owner-criterion-no-evidence.json")
    plan = store.create_from_contract(
        123, "demo.build", _agent_plan_contract_v1(), now=int(time.time())
    )

    class FakeHub:
        async def get_task(self, *_args):
            raise AssertionError("Unsubmitted criteria must not cause Hub reads")

    result = asyncio.run(_owner_hub_command(
        f"/taskplanaccept {plan.plan_id} ac_001 I reviewed the output.",
        telegram_user_id=123,
        update_id=923,
        hub=FakeHub(),
        settings=_settings(enabled=True),
        task_plans=store,
    ))
    assert "پذیرش ممکن نیست" in result
    current = store.get_for_user(plan.plan_id, 123, now=101)
    assert current is not None
    assert current.criterion_reviews == ()



def test_capability_catalogue_is_bounded_canonical_and_domain_filterable():
    from el_ai.capabilities import (
        CAPABILITY_DOMAINS,
        format_capability_catalogue,
        list_capabilities,
    )

    canonical = list_capabilities(include_aliases=False)
    assert len(canonical) == 59
    assert all(item.alias_of is None for item in canonical)
    assert set(item.domain for item in canonical) == set(CAPABILITY_DOMAINS)

    agent = format_capability_catalogue(
        include_aliases=False,
        domain="agent",
        max_chars=3_800,
    )
    assert "دامنه: agent" in agent
    assert "تحلیل ساختاریافتهٔ هدف و قصد" in agent
    assert "مجوز ابزار یا امکان اجرای عملیات نیست" in agent
    assert len(agent) <= 3_800

    all_items = format_capability_catalogue(
        include_aliases=False,
        max_chars=3_800,
    )
    assert "تعداد موارد: 59" in all_items
    assert "برنامه‌ریزی‌شده" in all_items
    assert len(all_items) <= 3_800

    with pytest.raises(ValueError, match="Unknown capability domain"):
        list_capabilities(domain="not-a-domain")


def test_capabilities_command_is_local_owner_read_only_and_needs_no_hub():
    from el_ai.main import BRIDGE_OWNER_COMMANDS, OWNER_HUB_COMMANDS, OWNER_BOT_COMMANDS

    all_items = asyncio.run(_owner_hub_command(
        "/capabilities",
        telegram_user_id=123,
        update_id=950,
        hub=None,
        settings=_settings(enabled=False),
    ))
    agent_items = asyncio.run(_owner_hub_command(
        "/capabilities agent",
        telegram_user_id=123,
        update_id=951,
        hub=None,
        settings=_settings(enabled=False),
    ))
    domains = asyncio.run(_owner_hub_command(
        "/capabilities domains",
        telegram_user_id=123,
        update_id=952,
        hub=None,
        settings=_settings(enabled=False),
    ))
    invalid = asyncio.run(_owner_hub_command(
        "/capabilities private-secrets",
        telegram_user_id=123,
        update_id=953,
        hub=None,
        settings=_settings(enabled=False),
    ))

    assert "تعداد موارد: 59" in all_items
    assert "دامنه: agent" in agent_items
    assert "مجوز ابزار یا امکان اجرای عملیات نیست" in agent_items
    assert "agent" in domains
    assert "دامنه نامعتبر" in invalid
    assert "/capabilities" in OWNER_HUB_COMMANDS
    assert "/capabilities" not in BRIDGE_OWNER_COMMANDS
    assert "capabilities" in {item["command"] for item in OWNER_BOT_COMMANDS}



def test_models_command_is_owner_only_read_only_and_validates_catalogue_contract():
    from el_ai.main import BRIDGE_OWNER_COMMANDS, OWNER_HUB_COMMANDS, OWNER_BOT_COMMANDS

    class FakeHub:
        async def list_models(self, telegram_user_id):
            assert telegram_user_id == 123
            return {
                "contract_version": "telegram_model_catalog.v1",
                "models": [
                    {
                        "provider": "ollama",
                        "model": "small-local",
                        "capabilities": {
                            "text": True,
                            "vision": False,
                            "audio": False,
                            "tool_calling": False,
                        },
                        "local": True,
                        "priority": 1,
                        "declared_available": True,
                    },
                    {
                        "provider": "moonshot",
                        "model": "remote-model",
                        "capabilities": {
                            "text": True,
                            "vision": True,
                            "audio": False,
                            "tool_calling": False,
                        },
                        "local": False,
                        "priority": 2,
                        "declared_available": False,
                    },
                ],
                "count": 2,
                "health_probes_performed": False,
                "inference_started": False,
                "selection_changed": False,
            }

    result = asyncio.run(_owner_hub_command(
        "/models",
        telegram_user_id=123,
        update_id=960,
        hub=FakeHub(),
        settings=_settings(enabled=True),
    ))

    assert "ollama/small-local" in result
    assert "Hub\nفقط اطلاعات پیکربندی نمایش داده می‌شود" in result
    assert "محلی" in result
    assert "moonshot/remote-model" in result
    assert "راه‌دور" in result
    assert "غیرفعال" in result
    assert "سلامت‌سنجی، انتخاب یا اجرای مدل انجام نشده" in result
    assert "/models" in OWNER_HUB_COMMANDS
    assert "/models" not in BRIDGE_OWNER_COMMANDS
    assert "models" in {item["command"] for item in OWNER_BOT_COMMANDS}


def test_models_command_requires_models_read_and_never_renders_invalid_or_executable_catalogue():
    class ForbiddenHub:
        async def list_models(self, _telegram_user_id):
            raise HubClientError("Forbidden", status_code=403)

    denied = asyncio.run(_owner_hub_command(
        "/models",
        telegram_user_id=123,
        update_id=961,
        hub=ForbiddenHub(),
        settings=_settings(enabled=True),
    ))
    assert "models:read" in denied
    assert "tools:read" in denied

    class InvalidHub:
        async def list_models(self, _telegram_user_id):
            return {
                "contract_version": "telegram_model_catalog.v1",
                "models": [],
                "count": 0,
                "health_probes_performed": False,
                "inference_started": True,
                "selection_changed": False,
            }

    invalid = asyncio.run(_owner_hub_command(
        "/models",
        telegram_user_id=123,
        update_id=962,
        hub=InvalidHub(),
        settings=_settings(enabled=True),
    ))
    assert "کاتالوگ مدل از Hub معتبر نیست" in invalid

    class ArgumentHub:
        async def list_models(self, _telegram_user_id):
            raise AssertionError("Unexpected Hub call for invalid arguments")

    usage = asyncio.run(_owner_hub_command(
        "/models extra",
        telegram_user_id=123,
        update_id=963,
        hub=ArgumentHub(),
        settings=_settings(enabled=True),
    ))
    assert "بدون آرگومان" in usage



def test_models_command_rejects_non_integer_count_and_incomplete_capabilities():
    class InvalidHub:
        def __init__(self, *, count=1, capabilities=None, models=None):
            self.count = count
            self.capabilities = capabilities or {
                "text": True,
                "vision": False,
                "audio": False,
                "tool_calling": False,
            }
            self.models = models

        async def list_models(self, _telegram_user_id):
            models = self.models
            if models is None:
                models = [{
                    "provider": "local",
                    "model": "small",
                    "capabilities": self.capabilities,
                    "local": True,
                    "priority": 1,
                    "declared_available": True,
                }]
            return {
                "contract_version": "telegram_model_catalog.v1",
                "models": models,
                "count": self.count,
                "health_probes_performed": False,
                "inference_started": False,
                "selection_changed": False,
            }

    valid_descriptor = {
        "provider": "local",
        "model": "small",
        "capabilities": {
            "text": True,
            "vision": False,
            "audio": False,
            "tool_calling": False,
        },
        "local": True,
        "priority": 1,
        "declared_available": True,
    }
    invalid_after_display_limit = [
        {**valid_descriptor, "model": f"small-{index}"} for index in range(10)
    ] + [{"provider": "malformed"}]

    for hub in (
        InvalidHub(count=True),
        InvalidHub(capabilities={"text": True}),
        InvalidHub(capabilities={
            "text": True,
            "vision": False,
            "audio": False,
            "tool_calling": 1,
        }),
        InvalidHub(count=11, models=invalid_after_display_limit),
        InvalidHub(models=[{**valid_descriptor, "provider": "local\nspoof"}]),
        InvalidHub(models=[{**valid_descriptor, "model": "small\tspoof"}]),
    ):
        result = asyncio.run(_owner_hub_command(
            "/models",
            telegram_user_id=123,
            update_id=964,
            hub=hub,
            settings=_settings(enabled=True),
        ))
        assert "کاتالوگ مدل از Hub معتبر نیست" in result


def test_openmontage_commands_are_owner_only_and_bridge_allowlisted():
    assert {"/openmontage", "/openmontageimport"} <= OWNER_HUB_COMMANDS
    assert {"/openmontage", "/openmontageimport"} <= BRIDGE_OWNER_COMMANDS
    assert any(item["command"] == "openmontageimport" for item in OWNER_BOT_COMMANDS)


def test_cloudflare_bridge_routes_openmontage_export_and_mp4_import_through_signed_file_transport(
    tmp_path, monkeypatch
):
    from el_ai.main import _bridge_update_id

    draft_id = "12345678-1234-4234-8234-123456789abc"
    export_zip = b"PK" + bytes((3, 4)) + b"openmontage-handoff"
    import_mp4 = bytes((0, 0, 0, 24)) + b"ftypisom-openmontage"
    jobs = [
        _bridge_job(
            {"command": "dispatch", "text": f"/openmontage {draft_id}"},
            job_id="c4b7d9a1-8f21-4c62-9a31-2b6d8e0f4a55",
        ),
        _bridge_job(
            {
                "command": "file",
                "file_id": "telegram-file-id",
                "file_size": len(import_mp4),
                "caption": f"/openmontageimport {draft_id}",
                "media_kind": "document",
            },
            job_id="d4b7d9a1-8f21-4c62-9a31-2b6d8e0f4a56",
        ),
    ]
    results = []
    deliveries = []
    uploads = []

    settings = Settings(
        telegram_bot_token=None,
        owner_ids=frozenset({123}),
        telegram_transport="cloudflare_bridge",
        telegram_bridge_url="https://bridge.example.test",
        telegram_bridge_shared_secret="x" * 40,
        hub_api_base_url="https://hub.example.test",
        hub_integration_enabled=True,
        local_agent_control_enabled=False,
        state_dir=tmp_path,
    )

    class FakeHub:
        async def download_openmontage_handoff(self, telegram_user_id, received_draft_id):
            assert telegram_user_id == 123
            assert received_draft_id == draft_id
            return export_zip

        async def upload_openmontage_media(
            self, telegram_user_id, received_draft_id, content, *, idempotency_key
        ):
            uploads.append((telegram_user_id, received_draft_id, content, idempotency_key))
            return {"draft_version": 7, "idempotent_replay": False}

        async def close(self):
            return None

    class FakeBridge:
        async def download_file(self, job):
            assert job.payload["file_id"] == "telegram-file-id"
            return import_mp4

        async def deliver_document(self, job, document, *, filename, caption):
            deliveries.append((job.job_id, document, filename, caption))
            return True

    class FakeBridgeWorker:
        def __init__(self, _bridge, handler):
            self.handler = handler

        async def run(self, stop):
            for job in jobs:
                results.append(await self.handler(job))
            stop.set()

    hub = FakeHub()
    monkeypatch.setattr("el_ai.main.load_or_create_client_id", lambda _path: "bridge-client")
    monkeypatch.setattr("el_ai.main._build_hub_client", lambda _settings, _client_id: hub)
    monkeypatch.setattr("el_ai.main.TelegramBridgeClient", lambda *_args, **_kwargs: FakeBridge())
    monkeypatch.setattr("el_ai.main.TelegramBridgeWorker", FakeBridgeWorker)

    asyncio.run(_run_cloudflare_bridge(settings))

    assert "بستهٔ تحویل OpenMontage" in results[0]
    assert deliveries == [(
        jobs[0].job_id,
        export_zip,
        f"openmontage-{draft_id[:8]}.zip",
        "بستهٔ تحویل تولید محتوا به OpenMontage · بدون اجرای خودکار یا مجوز انتشار",
    )]
    assert "نسخهٔ جدید Draft: 7" in results[1]
    assert uploads == [(
        123,
        draft_id,
        import_mp4,
        f"el-ai:123:{_bridge_update_id(jobs[1])}:openmontage-import",
    )]



def test_owner_device_commands_validate_contracts_and_remain_owner_only():
    from el_ai.main import OWNER_BOT_COMMANDS

    device_id = "99999999-9999-4999-8999-999999999999"
    task_id = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa"

    class FakeHub:
        async def list_devices(self, telegram_user_id):
            assert telegram_user_id == 123
            return {
                "contract_version": "telegram_device_registry.v1",
                "count": 1,
                "devices": [{
                    "device_id": device_id,
                    "platform": "windows",
                    "label": "Owner workstation",
                    "status": "active",
                    "runtime_state": "ready",
                    "granted_scopes": ["device.heartbeat", "app.launch"],
                }],
            }

        async def submit_device_app_launch(self, telegram_user_id, received_device_id, app, idempotency_key):
            assert telegram_user_id == 123
            assert received_device_id == device_id
            assert app == "notepad"
            assert len(idempotency_key) == 36
            return {
                "contract_version": "telegram_device_task.v1",
                "idempotent_replay": False,
                "task": {
                    "task_id": task_id, "device_id": device_id,
                    "action": "app.launch", "app": app, "status": "queued",
                },
            }

        async def get_device_task(self, telegram_user_id, received_device_id, received_task_id):
            assert telegram_user_id == 123
            assert received_device_id == device_id
            assert received_task_id == task_id
            return {
                "contract_version": "telegram_device_task.v1",
                "task_id": task_id, "device_id": device_id,
                "action": "app.launch", "app": "notepad",
                "status": "reported_succeeded", "outcome_verified": False,
            }

    hub = FakeHub()
    listed = asyncio.run(_owner_hub_command(
        "/devices", telegram_user_id=123, update_id=901,
        hub=hub, settings=_settings(enabled=True),
    ))
    queued = asyncio.run(_owner_hub_command(
        f"/deviceopen {device_id} notepad", telegram_user_id=123, update_id=902,
        hub=hub, settings=_settings(enabled=True),
    ))
    status = asyncio.run(_owner_hub_command(
        f"/devicestatus {device_id} {task_id}", telegram_user_id=123, update_id=903,
        hub=hub, settings=_settings(enabled=True),
    ))

    assert "Owner workstation" in listed
    assert "Device ID: " + device_id in listed
    assert "در صف HUB ثبت شد" in queued
    assert task_id in queued
    assert "تأیید مستقل" in status
    assert {"/devices", "/deviceopen", "/devicestatus"} <= OWNER_HUB_COMMANDS
    assert {"/devices", "/deviceopen", "/devicestatus"} <= BRIDGE_OWNER_COMMANDS
    assert {"devices", "deviceopen", "devicestatus"} <= {
        item["command"] for item in OWNER_BOT_COMMANDS
    }


def test_deviceopen_rejects_unlisted_app_without_calling_hub():
    class FakeHub:
        async def submit_device_app_launch(self, *_args):
            raise AssertionError("Unlisted applications must never reach HUB")

    rendered = asyncio.run(_owner_hub_command(
        "/deviceopen 99999999-9999-4999-8999-999999999999 powershell",
        telegram_user_id=123, update_id=904,
        hub=FakeHub(), settings=_settings(enabled=True),
    ))
    assert "نام برنامه مجاز نیست" in rendered


def test_agents_command_lists_only_public_metadata_and_requires_read_scope():
    class FakeHub:
        async def list_agents(self, telegram_user_id):
            assert telegram_user_id == 123
            return {
                "contract_version": "telegram_agent_registry.v1",
                "agents": [{
                    "name": "aria_architect",
                    "version": 1,
                    "description": "Review supplied project architecture.",
                    "allowed_tools": [],
                    "max_turns": 3,
                    "profile_digest": "a" * 64,
                }],
                "count": 1,
                "instructions_exposed": False,
                "execution_authorized": False,
            }

    rendered = asyncio.run(_owner_hub_command(
        "/agents", telegram_user_id=123, update_id=9901,
        hub=FakeHub(), settings=_settings(enabled=True)
    ))
    assert "aria_architect" in rendered
    assert "Review supplied project architecture." in rendered
    assert "دستورهای داخلی" in rendered
    assert "/agent GOAL" in rendered

    assert "/agents" in OWNER_HUB_COMMANDS
    assert "/agents" in BRIDGE_OWNER_COMMANDS
    assert any(item["command"] == "agents" for item in OWNER_BOT_COMMANDS)


def test_agent_command_uses_bounded_local_run_without_private_context():
    class FakeHub:
        async def run_agent(self, telegram_user_id, goal):
            assert telegram_user_id == 123
            assert goal == "Review this project's architecture"
            return {
                "contract_version": "telegram_agent_run.v1",
                "status": "completed",
                "answer": "The architecture is modular.",
                "error_code": None,
                "provider": "ollama",
                "model": "llama3.1",
                "turns": 2,
                "tool_calls": 0,
                "delegations": 1,
                "context_passage_count": 0,
                "context_sources": [],
                "permitted_tools": ["text.echo"],
                "external_side_effects_performed": False,
            }

    rendered = asyncio.run(_owner_hub_command(
        "/agent Review this project's architecture",
        telegram_user_id=123, update_id=9902,
        hub=FakeHub(), settings=_settings(enabled=True)
    ))
    assert "The architecture is modular." in rendered
    assert "ollama/llama3.1" in rendered
    assert "مصرف: 2 گام" in rendered
    assert "/agent" in OWNER_HUB_COMMANDS
    assert "/agent" in BRIDGE_OWNER_COMMANDS
    assert any(item["command"] == "agent" for item in OWNER_BOT_COMMANDS)


def test_agent_command_fails_closed_on_context_or_side_effect_contract_drift():
    class FakeHub:
        async def run_agent(self, *_args):
            return {
                "contract_version": "telegram_agent_run.v1",
                "status": "completed",
                "answer": "must not be shown",
                "turns": 1,
                "tool_calls": 0,
                "delegations": 0,
                "context_passage_count": 1,
                "context_sources": [{"reference": "memory://private"}],
                "permitted_tools": ["text.echo"],
                "external_side_effects_performed": False,
            }

    rendered = asyncio.run(_owner_hub_command(
        "/agent review private notes",
        telegram_user_id=123, update_id=9903,
        hub=FakeHub(), settings=_settings(enabled=True)
    ))
    assert "must not be shown" not in rendered
    assert "قرارداد امنیتی" in rendered


def test_agent_commands_explain_separate_opt_in_scopes():
    class FakeHub:
        async def list_agents(self, *_args):
            raise HubClientError("scope denied", status_code=403)

        async def run_agent(self, *_args):
            raise HubClientError("scope denied", status_code=403)

    listed = asyncio.run(_owner_hub_command(
        "/agents", telegram_user_id=123, update_id=9904,
        hub=FakeHub(), settings=_settings(enabled=True)
    ))
    executed = asyncio.run(_owner_hub_command(
        "/agent review", telegram_user_id=123, update_id=9905,
        hub=FakeHub(), settings=_settings(enabled=True)
    ))
    assert "agents:read" in listed
    assert "agents:run" in executed
    assert "حافظه" in executed


def test_agents_command_rejects_catalog_that_exposes_private_instructions():
    class FakeHub:
        async def list_agents(self, *_args):
            return {
                "contract_version": "telegram_agent_registry.v1",
                "agents": [{
                    "name": "aria_architect",
                    "version": 1,
                    "description": "Review architecture.",
                    "allowed_tools": [],
                    "max_turns": 3,
                    "profile_digest": "a" * 64,
                    "instructions": "private prompt",
                }],
                "count": 1,
                "instructions_exposed": False,
                "execution_authorized": False,
            }

    rendered = asyncio.run(_owner_hub_command(
        "/agents", telegram_user_id=123, update_id=9906,
        hub=FakeHub(), settings=_settings(enabled=True)
    ))
    assert "private prompt" not in rendered
    assert "معتبر نیست" in rendered
