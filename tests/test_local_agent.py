from __future__ import annotations

import asyncio
import httpx
import pytest

from el_ai.integrations import local_agent


TOKEN = "a" * 43
TASK_ID = "12345678-1234-4234-8234-123456789abc"
DEVICE = {
    "platform": "windows",
    "mode": "local",
    "remote_access": False,
    "supported_apps": ["notepad", "calculator", "explorer", "browser", "chatgpt"],
    "capabilities": ["device.heartbeat", "app.launch.allowlisted"],
}


def _client(handler):
    return local_agent.LocalAgentClient(
        "http://127.0.0.1:8765",
        token=TOKEN,
        transport=httpx.MockTransport(handler),
    )


def test_local_agent_url_rejects_non_loopback_and_path_urls():
    assert local_agent.validate_local_agent_url("http://127.0.0.1:8765") == "http://127.0.0.1:8765"
    for value in (
        "https://127.0.0.1:8765",
        "http://example.test:8765",
        "http://127.0.0.1:8765/v1",
        "http://user:pass@127.0.0.1:8765",
        "http://127.0.0.1:8765?token=x",
    ):
        with pytest.raises(ValueError):
            local_agent.validate_local_agent_url(value)


def test_token_is_validated_and_stored_with_readback(monkeypatch):
    state = {}

    class FakeStore:
        def save(self, username, record):
            state[username] = record

        def load(self, username):
            return state.get(username)

        def delete(self, username):
            state.pop(username, None)

    monkeypatch.setattr(local_agent, "KeyringCredentialStore", FakeStore)
    local_agent.store_local_agent_token(TOKEN)
    assert local_agent.load_local_agent_token() == TOKEN
    assert local_agent.local_agent_token_is_configured() is True
    assert local_agent.delete_local_agent_token() is True
    assert local_agent.load_local_agent_token() is None


def test_token_store_rejects_short_token():
    with pytest.raises(local_agent.LocalAgentError):
        local_agent.store_local_agent_token("short")


def test_device_status_requires_authenticated_bounded_local_contract():
    def handler(request):
        assert request.method == "GET"
        assert request.url.path == "/v1/device"
        assert request.headers["authorization"] == f"Bearer {TOKEN}"
        return httpx.Response(200, json=DEVICE)

    client = _client(handler)
    result = asyncio.run(client.status())
    assert result["platform"] == "windows"
    assert result["remote_access"] is False
    asyncio.run(client.close())


def test_device_status_rejects_remote_access_contract():
    def handler(_request):
        return httpx.Response(200, json={**DEVICE, "remote_access": True})

    client = _client(handler)
    with pytest.raises(local_agent.LocalAgentError):
        asyncio.run(client.status())
    asyncio.run(client.close())


def test_tasks_validate_and_sanitize_records():
    def handler(request):
        assert request.url.path == "/v1/tasks"
        return httpx.Response(200, json={"tasks": [{
            "task_id": TASK_ID,
            "app_alias": "notepad",
            "status": "pending",
            "run_at": "2026-12-01T10:00:00+00:00",
            "error": "must not be forwarded",
        }]})

    client = _client(handler)
    result = asyncio.run(client.tasks())
    assert result == [{
        "task_id": TASK_ID,
        "app_alias": "notepad",
        "status": "pending",
        "run_at": "2026-12-01T10:00:00+00:00",
    }]
    asyncio.run(client.close())


def test_launch_requires_fixed_alias_and_calls_only_allowlisted_route():
    seen = []

    def handler(request):
        seen.append((request.method, request.url.path))
        return httpx.Response(200, json={"alias": "notepad", "started": True})

    client = _client(handler)
    with pytest.raises(local_agent.LocalAgentError):
        asyncio.run(client.launch_app("powershell"))
    result = asyncio.run(client.launch_app("notepad"))
    assert result == {"alias": "notepad", "started": True}
    assert seen == [("POST", "/v1/apps/notepad/launch")]
    asyncio.run(client.close())


def test_cancel_requires_valid_uuid_and_confirmed_server_result():
    seen = []

    def handler(request):
        seen.append((request.method, request.url.path))
        return httpx.Response(200, json={"task_id": TASK_ID, "status": "cancelled"})

    client = _client(handler)
    with pytest.raises(local_agent.LocalAgentError):
        asyncio.run(client.cancel_task("not-a-uuid"))
    result = asyncio.run(client.cancel_task(TASK_ID))
    assert result == {"task_id": TASK_ID, "status": "cancelled"}
    assert seen == [("DELETE", f"/v1/tasks/{TASK_ID}")]
    asyncio.run(client.close())


def test_telegram_open_command_requires_explicit_confirmation():
    calls = []

    class FakeClient:
        async def launch_app(self, alias):
            calls.append(alias)
            return {"alias": alias, "started": True}

    client = FakeClient()
    denied = asyncio.run(local_agent.handle_owner_local_agent_command(client, "/winopen notepad"))
    assert "CONFIRM" in denied
    assert calls == []
    accepted = asyncio.run(
        local_agent.handle_owner_local_agent_command(client, "/winopen notepad CONFIRM")
    )
    assert "notepad" in accepted
    assert calls == ["notepad"]


def test_telegram_cancel_command_requires_confirmation_and_uuid():
    calls = []

    class FakeClient:
        async def cancel_task(self, task_id):
            calls.append(task_id)
            return {"task_id": task_id, "status": "cancelled"}

    client = FakeClient()
    denied = asyncio.run(local_agent.handle_owner_local_agent_command(client, f"/wincancel {TASK_ID}"))
    assert "CONFIRM" in denied
    assert calls == []
    accepted = asyncio.run(
        local_agent.handle_owner_local_agent_command(client, f"/wincancel {TASK_ID} CONFIRM")
    )
    assert TASK_ID in accepted
    assert calls == [TASK_ID]


def test_agent_command_is_inert_when_disabled():
    result = asyncio.run(local_agent.handle_owner_local_agent_command(None, "/winstatus"))
    assert "فعال نیست" in result


def test_unexpected_content_type_and_redirect_are_rejected():
    def handler(_request):
        return httpx.Response(302, headers={"Location": "https://example.test"})

    client = _client(handler)
    with pytest.raises(local_agent.LocalAgentError):
        asyncio.run(client.status())
    asyncio.run(client.close())
