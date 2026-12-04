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



def test_system_status_validates_and_returns_only_aggregate_fields():
    payload = {
        "platform": "windows",
        "cpu_percent": 12.5,
        "memory_total_bytes": 16_000_000_000,
        "memory_used_bytes": 8_000_000_000,
        "memory_available_bytes": 8_000_000_000,
        "memory_percent": 50.0,
        "disk_root": "C:\\\\",
        "disk_total_bytes": 100_000_000_000,
        "disk_used_bytes": 25_000_000_000,
        "disk_free_bytes": 75_000_000_000,
        "disk_percent": 25.0,
        "uptime_seconds": 3600,
        "process_count": 123,
        "username": "must not pass through",
    }

    def handler(request):
        assert request.url.path == "/v1/system/status"
        return httpx.Response(200, json=payload)

    client = _client(handler)
    result = asyncio.run(client.system_status())
    assert result["cpu_percent"] == 12.5
    assert result["memory_percent"] == 50.0
    assert result["disk_percent"] == 25.0
    assert result["uptime_seconds"] == 3600
    assert "username" not in result
    asyncio.run(client.close())


def test_system_status_rejects_invalid_percentages_and_sizes():
    payload = {
        "platform": "windows",
        "cpu_percent": 123.0,
        "memory_total_bytes": 100,
        "memory_used_bytes": 50,
        "memory_available_bytes": 50,
        "memory_percent": 50.0,
        "disk_root": "C:\\\\",
        "disk_total_bytes": 100,
        "disk_used_bytes": 25,
        "disk_free_bytes": 75,
        "disk_percent": 25.0,
        "uptime_seconds": 100,
        "process_count": 10,
    }
    client = _client(lambda _request: httpx.Response(200, json=payload))
    with pytest.raises(local_agent.LocalAgentError):
        asyncio.run(client.system_status())
    asyncio.run(client.close())


def test_process_inventory_is_bounded_and_sanitized():
    payload = {
        "count": 1,
        "processes": [{
            "pid": 42,
            "name": "explorer.exe",
            "memory_rss_bytes": 2_000_000,
        }],
        "command_line": "must not pass through",
    }

    def handler(request):
        assert request.url.path == "/v1/processes"
        assert request.url.params["limit"] == "1"
        return httpx.Response(200, json=payload)

    client = _client(handler)
    result = asyncio.run(client.processes(1))
    assert result == [{
        "pid": 42,
        "name": "explorer.exe",
        "memory_rss_bytes": 2_000_000,
    }]
    with pytest.raises(local_agent.LocalAgentError):
        asyncio.run(client.processes(51))
    asyncio.run(client.close())


def test_telegram_winstatus_includes_system_metrics():
    class FakeClient:
        async def status(self):
            return {"supported_apps": ["notepad", "calculator"]}

        async def system_status(self):
            return {
                "cpu_percent": 12.5,
                "memory_total_bytes": 16 * (1024 ** 3),
                "memory_used_bytes": 8 * (1024 ** 3),
                "memory_percent": 50.0,
                "disk_root": "C:\\\\",
                "disk_total_bytes": 100 * (1024 ** 3),
                "disk_used_bytes": 25 * (1024 ** 3),
                "disk_percent": 25.0,
                "uptime_seconds": 90_061,
                "process_count": 123,
            }

    result = asyncio.run(
        local_agent.handle_owner_local_agent_command(FakeClient(), "/winstatus")
    )
    assert "CPU: 12.5%" in result
    assert "RAM: 8.0/16.0 GiB" in result
    assert "Disk C:" in result
    assert "1 روز" in result
    assert "فرایندهای فعال: 123" in result


def test_telegram_winprocesses_has_a_small_limit_and_discloses_only_safe_fields():
    class FakeClient:
        async def processes(self, limit):
            assert limit == 1
            return [{
                "pid": 42,
                "name": "explorer.exe",
                "memory_rss_bytes": 2 * (1024 ** 2),
                "memory_percent": 1.25,
            }]

    result = asyncio.run(
        local_agent.handle_owner_local_agent_command(FakeClient(), "/winprocesses 1")
    )
    assert "explorer.exe" in result
    assert "PID: 42" in result
    assert "command line" in result
    assert "2.0 MiB" in result

    invalid = asyncio.run(
        local_agent.handle_owner_local_agent_command(FakeClient(), "/winprocesses 51")
    )
    assert "۱ تا ۵۰" in invalid


def test_nested_system_diagnostics_contract_is_normalized():
    payload = {
        "collected_at": "2026-11-30T12:00:00+00:00",
        "platform": {"system": "Windows", "release": "11", "architecture": "AMD64", "logical_cpu_count": 8},
        "cpu": {"usage_percent": 12.5},
        "memory": {"total_bytes": 16_000, "used_bytes": 8_000, "available_bytes": 8_000, "usage_percent": 50.0},
        "system_disk": {"total_bytes": 100_000, "used_bytes": 25_000, "free_bytes": 75_000, "usage_percent": 25.0},
        "network_totals": {"bytes_sent": 100, "bytes_received": 200},
        "uptime_seconds": 3600,
        "process_count": 123,
    }
    client = _client(lambda _request: httpx.Response(200, json=payload))
    result = asyncio.run(client.system_status())
    assert result["cpu_percent"] == 12.5
    assert result["memory_percent"] == 50.0
    assert result["disk_percent"] == 25.0
    assert result["process_count"] == 123
    asyncio.run(client.close())


def test_workspace_client_methods_are_path_bound_and_confirmed():
    seen = []
    def handler(request):
        seen.append((request.method, request.url.path, request.read()))
        if request.method == "GET" and request.url.path == "/v1/workspace":
            return httpx.Response(200, json={"root_label": "Documents/MR_SIAVASH_EL_AGENT", "entries": [
                {"name": "notes.txt", "kind": "file", "size_bytes": 12}
            ]})
        if request.method == "GET":
            return httpx.Response(200, json={"path": "notes.txt", "content": "hello"})
        if request.method == "PUT":
            return httpx.Response(200, json={"path": "notes.txt", "written_bytes": 5, "status": "written"})
        return httpx.Response(200, json={"path": "notes.txt", "status": "deleted"})

    client = _client(handler)
    assert asyncio.run(client.workspace_list()) == [
        {"name": "notes.txt", "kind": "file", "size_bytes": 12}
    ]
    assert asyncio.run(client.workspace_read("notes.txt")) == {"path": "notes.txt", "content": "hello"}
    assert asyncio.run(client.workspace_write("notes.txt", "hello"))["status"] == "written"
    assert asyncio.run(client.workspace_delete("notes.txt"))["status"] == "deleted"
    assert seen[2][0] == "PUT"
    assert b'"owner_confirmed":true' in seen[2][2]
    assert seen[3][0] == "DELETE"
    assert b'"owner_confirmed":true' in seen[3][2]
    with pytest.raises(local_agent.LocalAgentError):
        asyncio.run(client.workspace_read("../outside.txt"))
    asyncio.run(client.close())


def test_allowlisted_process_termination_client_rejects_other_names():
    seen = []
    def handler(request):
        seen.append(request)
        return httpx.Response(200, json={
            "pid": 42, "name": "notepad.exe", "status": "termination_requested"
        })
    client = _client(handler)
    with pytest.raises(local_agent.LocalAgentError):
        asyncio.run(client.terminate_process(42, "winlogon.exe"))
    result = asyncio.run(client.terminate_process(42, "notepad.exe"))
    assert result["status"] == "termination_requested"
    assert seen[0].url.path == "/v1/processes/42/terminate"
    assert b'"owner_confirmed":true' in seen[0].content
    asyncio.run(client.close())


def test_owner_operation_confirmation_is_single_use_owner_bound_and_expires(monkeypatch):
    store = local_agent.OwnerOperationConfirmations(ttl_seconds=15)
    code = store.issue(123, "workspace.delete", {"path": "notes.txt"})
    assert store.consume(456, code) is None
    assert store.consume(123, "00000000") is None
    assert store.consume(123, code) == ("workspace.delete", {"path": "notes.txt"})
    assert store.consume(123, code) is None

    now = [100.0]
    monkeypatch.setattr(local_agent.time, "monotonic", lambda: now[0])
    expired_store = local_agent.OwnerOperationConfirmations(ttl_seconds=15)
    expired = expired_store.issue(123, "workspace.delete", {"path": "notes.txt"})
    now[0] += 16
    assert expired_store.consume(123, expired) is None


def test_telegram_workspace_write_uses_second_owner_confirmation():
    calls = []
    class FakeClient:
        async def workspace_write(self, path, content):
            calls.append((path, content))
            return {"path": path, "status": "written"}

    confirmations = local_agent.OwnerOperationConfirmations()
    prepared = asyncio.run(local_agent.handle_owner_local_agent_command(
        FakeClient(), "/winwrite notes.txt | hello", owner_id=123, confirmations=confirmations
    ))
    assert "/winconfirm" in prepared
    assert calls == []
    code = prepared.split("/winconfirm ", 1)[1].split()[0]
    wrong_owner = asyncio.run(local_agent.handle_owner_local_agent_command(
        FakeClient(), f"/winconfirm {code}", owner_id=456, confirmations=confirmations
    ))
    assert "نامعتبر" in wrong_owner
    assert calls == []
    accepted = asyncio.run(local_agent.handle_owner_local_agent_command(
        FakeClient(), f"/winconfirm {code}", owner_id=123, confirmations=confirmations
    ))
    assert "ذخیره شد" in accepted
    assert calls == [("notes.txt", "hello")]


def test_fixed_diagnostic_client_catalogue_and_execution():
    seen = []
    def handler(request):
        seen.append((request.method, request.url.path, request.content))
        if request.method == "GET":
            return httpx.Response(200, json={"scripts": [
                {"id": "python.runtime", "runtime": "python", "description": "Python runtime", "mutating": False}
            ]})
        return httpx.Response(200, json={
            "id": "python.runtime", "runtime": "python",
            "result": {"version": "3.11.9", "implementation": "CPython"}
        })
    client = _client(handler)
    assert asyncio.run(client.diagnostic_scripts()) == [
        {"id": "python.runtime", "runtime": "python", "description": "Python runtime"}
    ]
    result = asyncio.run(client.run_diagnostic_script("python.runtime"))
    assert result["result"]["version"] == "3.11.9"
    assert seen[1][0] == "POST"
    assert b'"owner_confirmed":true' in seen[1][2]
    with pytest.raises(local_agent.LocalAgentError):
        asyncio.run(client.run_diagnostic_script("powershell.Get-Process"))
    asyncio.run(client.close())


def test_telegram_diagnostic_command_lists_and_runs_fixed_scripts():
    class FakeClient:
        async def diagnostic_scripts(self):
            return [{"id": "python.runtime", "runtime": "python", "description": "Python runtime"}]
        async def run_diagnostic_script(self, script_id):
            assert script_id == "python.runtime"
            return {"id": script_id, "runtime": "python", "result": {"version": "3.11.9"}}
    client = FakeClient()
    listing = asyncio.run(local_agent.handle_owner_local_agent_command(client, "/windiag"))
    assert "python.runtime" in listing
    result = asyncio.run(local_agent.handle_owner_local_agent_command(client, "/windiag python.runtime"))
    assert "3.11.9" in result
