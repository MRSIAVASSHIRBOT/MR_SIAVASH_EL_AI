"""Least-privilege client for the local Windows companion.

EL_AI talks only to EL_AGENT's authenticated loopback API. This module deliberately
exposes only authenticated, bounded local operations: status, scheduled tasks, fixed
application aliases, text files inside the dedicated workspace, and graceful stopping
of a few allowlisted desktop apps after a second owner confirmation.
"""
from __future__ import annotations

import hmac
import json
import math
import re
import secrets
import time
from urllib.parse import quote, urlsplit
from uuid import UUID

import httpx

from el_ai.integrations.secrets import KeyringCredentialStore, SecretStoreError

KEYRING_USERNAME = "local-agent-api-token"
_TOKEN_PATTERN = re.compile(r"[A-Za-z0-9_-]{40,128}\Z")
_ALLOWED_APPS = frozenset({"notepad", "calculator", "explorer", "browser", "chatgpt"})
_TASK_STATUSES = frozenset({
    "pending", "running", "completed", "failed", "cancelled",
    "unknown_outcome", "missed",
})
_MAX_RESPONSE_BYTES = 32 * 1024


class LocalAgentError(RuntimeError):
    """Sanitized local-agent configuration, transport, or contract failure."""


def validate_local_agent_url(value: str) -> str:
    """Accept an HTTP loopback origin only; never allow a remote host or proxy URL."""
    parsed = urlsplit(value.strip())
    try:
        port = parsed.port
    except ValueError as exc:
        raise ValueError("EL_AGENT_API_BASE_URL contains an invalid port") from exc
    if (
        parsed.scheme != "http"
        or parsed.hostname not in {"127.0.0.1", "localhost", "::1"}
        or parsed.username is not None
        or parsed.password is not None
        or parsed.path not in {"", "/"}
        or parsed.query
        or parsed.fragment
        or (port is not None and not 1 <= port <= 65535)
    ):
        raise ValueError("EL_AGENT_API_BASE_URL must be an HTTP loopback origin")
    return f"http://{parsed.netloc}"


def _validate_token(value: object) -> str:
    if not isinstance(value, str) or _TOKEN_PATTERN.fullmatch(value) is None:
        raise LocalAgentError("EL_AGENT API token is missing or invalid")
    return value


def store_local_agent_token(token: str) -> None:
    """Store the local API bearer token in the trusted OS credential manager."""
    value = _validate_token(token)
    try:
        store = KeyringCredentialStore()
        store.save(KEYRING_USERNAME, {"token": value})
        record = store.load(KEYRING_USERNAME)
    except SecretStoreError:
        raise LocalAgentError("Trusted OS credential storage is unavailable") from None
    if not isinstance(record, dict) or not isinstance(record.get("token"), str):
        raise LocalAgentError("Could not verify the saved EL_AGENT credential")
    if not hmac.compare_digest(record["token"], value):
        raise LocalAgentError("OS credential storage read-back verification failed")


def load_local_agent_token() -> str | None:
    """Load the local API bearer token without any plaintext fallback."""
    try:
        record = KeyringCredentialStore().load(KEYRING_USERNAME)
    except SecretStoreError:
        raise LocalAgentError("Trusted OS credential storage is unavailable") from None
    if record is None:
        return None
    return _validate_token(record.get("token"))


def delete_local_agent_token() -> bool:
    """Remove the local API token from the OS credential manager."""
    try:
        store = KeyringCredentialStore()
        existing = store.load(KEYRING_USERNAME)
        if existing is None:
            return False
        store.delete(KEYRING_USERNAME)
        return True
    except SecretStoreError:
        raise LocalAgentError("Could not remove the EL_AGENT credential from the OS vault") from None


def local_agent_token_is_configured() -> bool:
    return load_local_agent_token() is not None


def _unique_json_object(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate JSON key")
        result[key] = value
    return result


class LocalAgentClient:
    """Authenticated loopback-only client for the bounded EL_AGENT API."""

    def __init__(
        self,
        base_url: str,
        *,
        token: str | None = None,
        timeout_seconds: float = 5.0,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.base_url = validate_local_agent_url(base_url)
        if not 1 <= timeout_seconds <= 15:
            raise ValueError("Local Agent timeout must be between 1 and 15 seconds")
        credential = _validate_token(token) if token is not None else load_local_agent_token()
        if credential is None:
            raise LocalAgentError(
                "EL_AGENT token is not configured; run el-ai agent-token set first"
            )
        self._client = httpx.AsyncClient(
            base_url=self.base_url.rstrip("/") + "/",
            timeout=httpx.Timeout(timeout_seconds),
            follow_redirects=False,
            trust_env=False,
            transport=transport,
            headers={"Authorization": f"Bearer {credential}", "Accept": "application/json"},
        )

    async def close(self) -> None:
        await self._client.aclose()

    async def _request(
        self,
        method: str,
        path: str,
        *,
        payload: dict[str, object] | None = None,
        idempotency_key: str | None = None,
        max_response_bytes: int = _MAX_RESPONSE_BYTES,
    ) -> dict[str, object]:
        headers = {}
        if idempotency_key is not None:
            if not 1 <= len(idempotency_key) <= 128:
                raise LocalAgentError("Idempotency key is invalid")
            headers["Idempotency-Key"] = idempotency_key
        try:
            response = await self._client.request(
                method,
                path,
                json=payload,
                headers=headers,
            )
            raw = await response.aread()
        except httpx.TimeoutException:
            raise LocalAgentError("EL_AGENT did not respond before the local timeout") from None
        except httpx.HTTPError:
            raise LocalAgentError("EL_AGENT loopback API is unavailable") from None

        if len(raw) > max_response_bytes:
            raise LocalAgentError("EL_AGENT response exceeded the size limit")
        if response.status_code < 200 or response.status_code >= 300:
            if response.status_code == 401:
                raise LocalAgentError("EL_AGENT rejected its local API token")
            if response.status_code == 404:
                raise LocalAgentError("The requested EL_AGENT resource was not found")
            if response.status_code == 409:
                raise LocalAgentError("EL_AGENT rejected the operation because its state changed")
            if response.status_code == 422:
                raise LocalAgentError("EL_AGENT rejected the request parameters")
            raise LocalAgentError(f"EL_AGENT returned HTTP {response.status_code}")
        media_type = response.headers.get("content-type", "").split(";", 1)[0].strip().lower()
        if media_type != "application/json":
            raise LocalAgentError("EL_AGENT returned an unexpected response type")
        try:
            decoded = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique_json_object)
        except (UnicodeDecodeError, json.JSONDecodeError, ValueError):
            raise LocalAgentError("EL_AGENT returned invalid JSON") from None
        if not isinstance(decoded, dict):
            raise LocalAgentError("EL_AGENT response must be a JSON object")
        return decoded

    async def status(self) -> dict[str, object]:
        data = await self._request("GET", "/v1/device")
        if (
            data.get("platform") != "windows"
            or data.get("mode") != "local"
            or data.get("remote_access") is not False
        ):
            raise LocalAgentError("EL_AGENT device contract does not match the local Windows profile")
        apps = data.get("supported_apps")
        capabilities = data.get("capabilities")
        if (
            not isinstance(apps, list)
            or len(apps) > len(_ALLOWED_APPS)
            or any(not isinstance(item, str) or item not in _ALLOWED_APPS for item in apps)
            or not isinstance(capabilities, list)
            or len(capabilities) > 32
            or any(not isinstance(item, str) or len(item) > 80 for item in capabilities)
        ):
            raise LocalAgentError("EL_AGENT returned an invalid capability catalogue")
        return {
            "platform": "windows",
            "mode": "local",
            "remote_access": False,
            "supported_apps": sorted(set(apps)),
            "capabilities": sorted(set(capabilities)),
        }

    async def system_status(self) -> dict[str, int | float | str]:
        """Read and normalize the bounded system diagnostics contract."""
        data = await self._request("GET", "/v1/system/status")
        if "cpu_percent" in data:
            normalized = data
        else:
            platform_info = data.get("platform")
            cpu = data.get("cpu")
            memory = data.get("memory")
            disk = data.get("system_disk")
            if not all(isinstance(item, dict) for item in (platform_info, cpu, memory, disk)):
                raise LocalAgentError("EL_AGENT returned invalid system telemetry")
            if platform_info.get("system") != "Windows":
                raise LocalAgentError("EL_AGENT returned an unsupported platform")
            normalized = {
                "platform": "windows",
                "cpu_percent": cpu.get("usage_percent"),
                "memory_total_bytes": memory.get("total_bytes"),
                "memory_used_bytes": memory.get("used_bytes"),
                "memory_available_bytes": memory.get("available_bytes"),
                "memory_percent": memory.get("usage_percent"),
                "disk_root": "System volume",
                "disk_total_bytes": disk.get("total_bytes"),
                "disk_used_bytes": disk.get("used_bytes"),
                "disk_free_bytes": disk.get("free_bytes"),
                "disk_percent": disk.get("usage_percent"),
                "uptime_seconds": data.get("uptime_seconds"),
                "process_count": data.get("process_count"),
            }
        integer_fields = (
            "memory_total_bytes", "memory_used_bytes", "memory_available_bytes",
            "disk_total_bytes", "disk_used_bytes", "disk_free_bytes",
            "uptime_seconds", "process_count",
        )
        for field in integer_fields:
            value = normalized.get(field)
            if isinstance(value, bool) or not isinstance(value, int) or value < 0:
                raise LocalAgentError("EL_AGENT returned invalid system telemetry")
        numeric_fields = ("cpu_percent", "memory_percent", "disk_percent")
        for field in numeric_fields:
            value = normalized.get(field)
            if (
                isinstance(value, bool)
                or not isinstance(value, (int, float))
                or not math.isfinite(float(value))
                or not 0 <= float(value) <= 100
            ):
                raise LocalAgentError("EL_AGENT returned invalid system telemetry")
        if (
            normalized.get("platform") != "windows"
            or normalized["memory_total_bytes"] <= 0
            or normalized["disk_total_bytes"] <= 0
            or normalized["memory_used_bytes"] > normalized["memory_total_bytes"]
            or normalized["memory_available_bytes"] > normalized["memory_total_bytes"]
            or normalized["disk_used_bytes"] > normalized["disk_total_bytes"]
            or normalized["disk_free_bytes"] > normalized["disk_total_bytes"]
            or not isinstance(normalized.get("disk_root"), str)
            or len(normalized["disk_root"]) > 32
        ):
            raise LocalAgentError("EL_AGENT returned invalid system telemetry")
        return {
            "platform": "windows",
            "cpu_percent": round(float(normalized["cpu_percent"]), 1),
            "memory_total_bytes": normalized["memory_total_bytes"],
            "memory_used_bytes": normalized["memory_used_bytes"],
            "memory_available_bytes": normalized["memory_available_bytes"],
            "memory_percent": round(float(normalized["memory_percent"]), 1),
            "disk_root": normalized["disk_root"],
            "disk_total_bytes": normalized["disk_total_bytes"],
            "disk_used_bytes": normalized["disk_used_bytes"],
            "disk_free_bytes": normalized["disk_free_bytes"],
            "disk_percent": round(float(normalized["disk_percent"]), 1),
            "uptime_seconds": normalized["uptime_seconds"],
            "process_count": normalized["process_count"],
        }

    async def processes(self, limit: int = 10) -> list[dict[str, int | str]]:
        """Read a small process inventory without paths, command lines or handles."""
        if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 50:
            raise LocalAgentError("Process limit must be between 1 and 50")
        data = await self._request("GET", f"/v1/processes?limit={limit}")
        raw_processes = data.get("processes")
        if not isinstance(raw_processes, list) or len(raw_processes) > limit:
            raise LocalAgentError("EL_AGENT returned an invalid process inventory")
        result: list[dict[str, int | str]] = []
        seen_pids: set[int] = set()
        for item in raw_processes:
            if not isinstance(item, dict):
                raise LocalAgentError("EL_AGENT returned an invalid process record")
            pid, name, memory_bytes = item.get("pid"), item.get("name"), item.get("memory_rss_bytes")
            if (
                isinstance(pid, bool) or not isinstance(pid, int) or pid <= 0 or pid in seen_pids
                or not isinstance(name, str) or not name or len(name) > 100
                or any(ord(char) < 32 or ord(char) == 127 for char in name)
                or isinstance(memory_bytes, bool) or not isinstance(memory_bytes, int) or memory_bytes < 0
            ):
                raise LocalAgentError("EL_AGENT returned an invalid process record")
            seen_pids.add(pid)
            result.append({"pid": pid, "name": name, "memory_rss_bytes": memory_bytes})
        return result

    async def diagnostic_scripts(self) -> list[dict[str, object]]:
        data = await self._request("GET", "/v1/scripts")
        raw = data.get("scripts")
        allowed = {"python.runtime", "powershell.version", "powershell.os_summary"}
        if not isinstance(raw, list) or len(raw) > len(allowed):
            raise LocalAgentError("EL_AGENT returned an invalid diagnostic catalogue")
        result = []
        seen = set()
        for item in raw:
            if not isinstance(item, dict):
                raise LocalAgentError("EL_AGENT returned an invalid diagnostic entry")
            script_id, runtime, description = item.get("id"), item.get("runtime"), item.get("description")
            if (
                script_id not in allowed or script_id in seen
                or runtime not in {"python", "powershell"}
                or not isinstance(description, str) or len(description) > 160
                or item.get("mutating") is not False
            ):
                raise LocalAgentError("EL_AGENT returned an invalid diagnostic entry")
            seen.add(script_id)
            result.append({"id": script_id, "runtime": runtime, "description": description})
        return result

    async def run_diagnostic_script(self, script_id: str) -> dict[str, object]:
        allowed = {"python.runtime", "powershell.version", "powershell.os_summary"}
        if not isinstance(script_id, str) or script_id not in allowed:
            raise LocalAgentError("Diagnostic script is not allowlisted")
        data = await self._request(
            "POST", f"/v1/scripts/{script_id}/run", payload={"owner_confirmed": True}
        )
        if data.get("id") != script_id or data.get("runtime") not in {"python", "powershell"}:
            raise LocalAgentError("EL_AGENT returned an invalid diagnostic result")
        result = data.get("result")
        if not isinstance(result, (str, dict)):
            raise LocalAgentError("EL_AGENT returned an invalid diagnostic result")
        if len(json.dumps(result, ensure_ascii=False).encode("utf-8")) > 4096:
            raise LocalAgentError("EL_AGENT diagnostic result exceeded its size limit")
        return {"id": script_id, "runtime": data["runtime"], "result": result}

    async def workspace_list(self, limit: int = 100) -> list[dict[str, object]]:
        if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 100:
            raise LocalAgentError("Workspace limit must be between 1 and 100")
        data = await self._request("GET", f"/v1/workspace?limit={limit}")
        entries = data.get("entries")
        if not isinstance(entries, list) or len(entries) > limit:
            raise LocalAgentError("EL_AGENT returned an invalid workspace listing")
        result = []
        for entry in entries:
            if not isinstance(entry, dict):
                raise LocalAgentError("EL_AGENT returned an invalid workspace entry")
            name, kind, size = entry.get("name"), entry.get("kind"), entry.get("size_bytes")
            if (
                not isinstance(name, str) or not name or len(name) > 120
                or kind not in {"file", "directory"}
                or (size is not None and (isinstance(size, bool) or not isinstance(size, int) or size < 0))
            ):
                raise LocalAgentError("EL_AGENT returned an invalid workspace entry")
            result.append({"name": name, "kind": kind, "size_bytes": size})
        return result

    async def workspace_read(self, relative_path: str) -> dict[str, str]:
        if not isinstance(relative_path, str) or not relative_path or len(relative_path) > 240:
            raise LocalAgentError("Workspace path is invalid")
        encoded = quote(relative_path, safe="/")
        data = await self._request(
            "GET", f"/v1/workspace/{encoded}", max_response_bytes=1_100_000
        )
        content = data.get("content")
        if (
            data.get("path") != relative_path or not isinstance(content, str)
            or len(content.encode("utf-8")) > 1_000_000
        ):
            raise LocalAgentError("EL_AGENT returned an invalid workspace file")
        return {"path": relative_path, "content": content}

    async def workspace_write(self, relative_path: str, content: str) -> dict[str, object]:
        if not isinstance(content, str) or len(content.encode("utf-8")) > 1_000_000:
            raise LocalAgentError("Workspace text must not exceed 1 MB")
        encoded = quote(relative_path, safe="/")
        data = await self._request(
            "PUT", f"/v1/workspace/{encoded}",
            payload={"content": content, "owner_confirmed": True},
        )
        if data.get("path") != relative_path or data.get("status") != "written":
            raise LocalAgentError("EL_AGENT did not confirm the workspace write")
        return data

    async def workspace_delete(self, relative_path: str) -> dict[str, object]:
        encoded = quote(relative_path, safe="/")
        data = await self._request(
            "DELETE", f"/v1/workspace/{encoded}", payload={"owner_confirmed": True}
        )
        if data.get("path") != relative_path or data.get("status") != "deleted":
            raise LocalAgentError("EL_AGENT did not confirm the workspace delete")
        return data

    async def terminate_process(self, pid: int, expected_name: str) -> dict[str, object]:
        allowed = {"notepad.exe", "calc.exe", "calculatorapp.exe", "mspaint.exe"}
        if isinstance(pid, bool) or not isinstance(pid, int) or pid <= 0:
            raise LocalAgentError("Process ID is invalid")
        if not isinstance(expected_name, str) or expected_name.casefold() not in allowed:
            raise LocalAgentError("Only Notepad, Calculator and Paint can be stopped")
        data = await self._request(
            "POST", f"/v1/processes/{pid}/terminate",
            payload={"expected_name": expected_name, "owner_confirmed": True},
        )
        if data.get("pid") != pid or data.get("name") != expected_name.casefold() or data.get("status") != "termination_requested":
            raise LocalAgentError("EL_AGENT did not confirm the process operation")
        return data

    async def tasks(self) -> list[dict[str, object]]:
        data = await self._request("GET", "/v1/tasks")
        raw_tasks = data.get("tasks")
        if not isinstance(raw_tasks, list) or len(raw_tasks) > 100:
            raise LocalAgentError("EL_AGENT returned an invalid scheduled-task list")
        tasks: list[dict[str, object]] = []
        for item in raw_tasks:
            if not isinstance(item, dict):
                raise LocalAgentError("EL_AGENT returned an invalid scheduled-task record")
            try:
                task_id = str(UUID(str(item.get("task_id"))))
            except (ValueError, TypeError, AttributeError):
                raise LocalAgentError("EL_AGENT returned an invalid task identifier") from None
            app_alias = item.get("app_alias")
            status = item.get("status")
            run_at = item.get("run_at")
            if (
                not isinstance(app_alias, str)
                or app_alias not in _ALLOWED_APPS
                or not isinstance(status, str)
                or status not in _TASK_STATUSES
                or not isinstance(run_at, str)
                or len(run_at) > 80
            ):
                raise LocalAgentError("EL_AGENT returned an invalid scheduled-task record")
            tasks.append({
                "task_id": task_id,
                "app_alias": app_alias,
                "status": status,
                "run_at": run_at,
            })
        return tasks

    async def launch_app(self, alias: str) -> dict[str, object]:
        if not isinstance(alias, str) or alias not in _ALLOWED_APPS:
            raise LocalAgentError("Application alias is not allowlisted")
        data = await self._request("POST", f"/v1/apps/{alias}/launch")
        if data.get("alias") != alias or data.get("started") is not True:
            raise LocalAgentError("EL_AGENT did not confirm the application launch")
        return {"alias": alias, "started": True}

    async def cancel_task(self, task_id: str) -> dict[str, object]:
        try:
            normalized_id = str(UUID(task_id))
        except (ValueError, TypeError, AttributeError):
            raise LocalAgentError("Task identifier must be a valid UUID") from None
        data = await self._request("DELETE", f"/v1/tasks/{normalized_id}")
        if data.get("task_id") != normalized_id or data.get("status") != "cancelled":
            raise LocalAgentError("EL_AGENT did not confirm task cancellation")
        return {"task_id": normalized_id, "status": "cancelled"}


class OwnerOperationConfirmations:
    """Short-lived, owner-bound confirmation codes for mutating device operations."""

    def __init__(self, *, ttl_seconds: int = 90) -> None:
        if not 15 <= ttl_seconds <= 300:
            raise ValueError("Confirmation lifetime must be between 15 and 300 seconds")
        self._ttl = ttl_seconds
        self._pending: dict[int, tuple[str, str, dict[str, object], float]] = {}

    def issue(self, owner_id: int, action: str, payload: dict[str, object]) -> str:
        if isinstance(owner_id, bool) or not isinstance(owner_id, int) or owner_id <= 0:
            raise LocalAgentError("Owner identity is required for confirmation")
        code = f"{secrets.randbelow(100_000_000):08d}"
        self._pending[owner_id] = (code, action, dict(payload), time.monotonic() + self._ttl)
        return code

    def consume(self, owner_id: int, code: str) -> tuple[str, dict[str, object]] | None:
        pending = self._pending.get(owner_id)
        if pending is None:
            return None
        expected, action, payload, expires_at = pending
        if time.monotonic() >= expires_at:
            self._pending.pop(owner_id, None)
            return None
        if not isinstance(code, str) or not hmac.compare_digest(expected, code):
            return None
        self._pending.pop(owner_id, None)
        return action, payload


async def handle_owner_local_agent_command(
    client: LocalAgentClient | None,
    text: str,
    *,
    owner_id: int | None = None,
    confirmations: OwnerOperationConfirmations | None = None,
) -> str:
    """Handle only fixed owner commands; never parse or execute free-form OS commands."""
    if client is None:
        return (
            "اتصال محلی EL_AGENT فعال نیست. ابتدا LOCAL_AGENT_CONTROL_ENABLED=true را تنظیم کن "
            "و توکن را با el-ai agent-token set در خزانه امن سیستم ذخیره کن."
        )
    parts = text.strip().split(maxsplit=1)
    command = parts[0].split("@", 1)[0].lower() if parts else ""
    argument = parts[1].strip() if len(parts) > 1 else ""
    try:
        if command == "/winstatus":
            if argument:
                return "روش استفاده: /winstatus"
            status = await client.status()
            metrics = await client.system_status()
            apps = ", ".join(status["supported_apps"]) or "هیچ برنامه‌ای"
            total_ram_gib = metrics["memory_total_bytes"] / (1024 ** 3)
            used_ram_gib = metrics["memory_used_bytes"] / (1024 ** 3)
            total_disk_gib = metrics["disk_total_bytes"] / (1024 ** 3)
            used_disk_gib = metrics["disk_used_bytes"] / (1024 ** 3)
            uptime = int(metrics["uptime_seconds"])
            days, remainder = divmod(uptime, 86_400)
            hours, remainder = divmod(remainder, 3_600)
            minutes = remainder // 60
            uptime_text = f"{days} روز، {hours} ساعت و {minutes} دقیقه"
            return (
                "وضعیت عامل محلی ویندوز: متصل و پاسخ‌گو\n"
                "سیستم‌عامل: Windows\n"
                "نوع اجرا: محلی · بدون دسترسی ورودی شبکه\n"
                f"CPU: {metrics['cpu_percent']:.1f}%\n"
                f"RAM: {used_ram_gib:.1f}/{total_ram_gib:.1f} GiB ({metrics['memory_percent']:.1f}%)\n"
                f"Disk {str(metrics['disk_root']).rstrip(chr(92) + '/')}: {used_disk_gib:.1f}/{total_disk_gib:.1f} GiB ({metrics['disk_percent']:.1f}%)\n"
                f"زمان روشن‌بودن: {uptime_text}\n"
                f"فرایندهای فعال: {metrics['process_count']}\n"
                f"برنامه‌های مجاز برای اجرا: {apps}\n"
                "دسترسی Shell و اجرای آزاد: غیرفعال"
            )
        if command == "/winprocesses":
            limit = 10
            if argument:
                try:
                    limit = int(argument)
                except ValueError:
                    return "روش استفاده: /winprocesses [1 تا 50]"
                if not 1 <= limit <= 50:
                    return "تعداد باید بین ۱ تا ۵۰ باشد."
            processes = await client.processes(limit)
            if not processes:
                return "فهرست فرایندهای قابل‌مشاهده خالی است."
            lines = [f"فرایندهای ویندوز بر اساس مصرف RAM ({len(processes)} مورد):"]
            for item in processes:
                memory_mib = int(item["memory_rss_bytes"]) / (1024 ** 2)
                lines.append(
                    f"• {item['name']} | PID: {item['pid']} | RAM: {memory_mib:.1f} MiB"
                )
            lines.append("این فهرست فقط‌خواندنی است؛ command line و مسیر فایل‌ها نمایش داده نمی‌شوند.")
            return "\n".join(lines)
        if command == "/windiag":
            if not argument:
                scripts = await client.diagnostic_scripts()
                if not scripts:
                    return "هیچ ابزار تشخیصی ثابتی در EL_AGENT فعال نیست."
                lines = ["اسکریپت‌های تشخیصی ثابت و فقط‌خواندنی:"]
                for item in scripts:
                    lines.append(f"• {item['id']} ({item['runtime']}): {item['description']}")
                lines.append("برای اجرا: /windiag SCRIPT_ID")
                return "\\n".join(lines)
            result = await client.run_diagnostic_script(argument)
            rendered = json.dumps(result["result"], ensure_ascii=False, indent=2)
            return f"نتیجه تشخیص {result['id']}:\\n{rendered[:2500]}"
        if command == "/winfiles":
            limit = 30
            if argument:
                try:
                    limit = int(argument)
                except ValueError:
                    return "روش استفاده: /winfiles [1 تا 100]"
            entries = await client.workspace_list(limit)
            if not entries:
                return "پوشه امن EL_AGENT خالی است."
            lines = ["فایل‌های فضای کاری مجاز (Documents/MR_SIAVASH_EL_AGENT):"]
            for entry in entries:
                size = entry["size_bytes"]
                size_text = "" if size is None else f" · {int(size) / 1024:.1f} KiB"
                lines.append(f"• {entry['kind']}: {entry['name']}{size_text}")
            return "\n".join(lines)
        if command == "/winread":
            if not argument:
                return "روش استفاده: /winread RELATIVE_PATH"
            result = await client.workspace_read(argument)
            content = result["content"]
            if len(content) > 3000:
                content = content[:3000] + "\n… (ادامه فایل در تلگرام نمایش داده نشد)"
            return f"محتوای {result['path']}:\n{content}"
        if command == "/winwrite":
            if owner_id is None or confirmations is None:
                return "تأیید مالک برای این عملیات در دسترس نیست."
            relative_path, separator, content = argument.partition("|")
            relative_path, content = relative_path.strip(), content.lstrip()
            if not separator or not relative_path or not content:
                return "روش استفاده: /winwrite RELATIVE_PATH | CONTENT"
            if len(content.encode("utf-8")) > 1_000_000:
                return "حجم متن بیش از ۱ مگابایت است."
            code = confirmations.issue(owner_id, "workspace.write", {
                "path": relative_path, "content": content,
            })
            return (
                f"درخواست نوشتن فایل {relative_path} آماده است.\n"
                f"برای تأیید نهایی تا ۹۰ ثانیه دیگر بفرست: /winconfirm {code}\n"
                "برای لغو، هیچ کاری نکن؛ درخواست خودکار منقضی می‌شود."
            )
        if command == "/windelete":
            if owner_id is None or confirmations is None or not argument:
                return "روش استفاده: /windelete RELATIVE_PATH"
            code = confirmations.issue(owner_id, "workspace.delete", {"path": argument})
            return (
                f"درخواست حذف فایل {argument} آماده است.\n"
                f"برای تأیید نهایی تا ۹۰ ثانیه دیگر بفرست: /winconfirm {code}"
            )
        if command == "/winstop":
            if owner_id is None or confirmations is None:
                return "تأیید مالک برای این عملیات در دسترس نیست."
            fields = argument.split()
            if len(fields) != 2 or not fields[0].isdigit():
                return "روش استفاده: /winstop PID PROCESS_NAME"
            pid = int(fields[0])
            name = fields[1].casefold()
            if name not in {"notepad.exe", "calc.exe", "calculatorapp.exe", "mspaint.exe"}:
                return "فقط Notepad، Calculator و Paint قابل توقف هستند."
            code = confirmations.issue(owner_id, "process.terminate", {
                "pid": pid, "name": name,
            })
            return (
                f"درخواست توقف عادی {name} با PID {pid} آماده است.\n"
                f"برای تأیید نهایی تا ۹۰ ثانیه دیگر بفرست: /winconfirm {code}"
            )
        if command == "/winconfirm":
            if owner_id is None or confirmations is None:
                return "تأیید مالک برای این عملیات در دسترس نیست."
            pending = confirmations.consume(owner_id, argument)
            if pending is None:
                return "کد تأیید نامعتبر یا منقضی شده است؛ هیچ عملیاتی انجام نشد."
            action, payload = pending
            if action == "workspace.write":
                result = await client.workspace_write(str(payload["path"]), str(payload["content"]))
                return f"فایل با موفقیت ذخیره شد: {result['path']}"
            if action == "workspace.delete":
                result = await client.workspace_delete(str(payload["path"]))
                return f"فایل حذف شد: {result['path']}"
            if action == "process.terminate":
                result = await client.terminate_process(int(payload["pid"]), str(payload["name"]))
                return f"درخواست توقف عادی برنامه ثبت شد: {result['name']} · PID {result['pid']}"
            return "نوع عملیات تأییدشده پشتیبانی نمی‌شود."
        if command == "/wintasks":
            limit = 10
            if argument:
                try:
                    limit = int(argument)
                except ValueError:
                    return "روش استفاده: /wintasks [1 تا 15]"
                if not 1 <= limit <= 15:
                    return "تعداد باید بین ۱ تا ۱۵ باشد."
            tasks = await client.tasks()
            tasks.sort(key=lambda item: str(item["run_at"]), reverse=True)
            selected = tasks[:limit]
            if not selected:
                return "در EL_AGENT وظیفه زمان‌بندی‌شده‌ای ثبت نشده است."
            status_labels = {
                "pending": "در انتظار",
                "running": "در حال اجرا",
                "completed": "تکمیل‌شده",
                "failed": "ناموفق",
                "cancelled": "لغوشده",
                "unknown_outcome": "نتیجه نامشخص",
                "missed": "از دست‌رفته",
            }
            lines = [f"وظایف زمان‌بندی‌شده ویندوز ({len(selected)} مورد):"]
            for item in selected:
                lines.append(
                    f"• {item['app_alias']} | {status_labels[str(item['status'])]}\n"
                    f"  زمان: {item['run_at']}\n"
                    f"  شناسه: {item['task_id']}"
                )
            return "\n".join(lines)
        if command == "/winopen":
            fields = argument.split()
            if len(fields) != 2 or fields[1] != "CONFIRM":
                return "روش استفاده: /winopen APP CONFIRM\nبرنامه‌های مجاز: notepad, calculator, explorer, browser, chatgpt"
            result = await client.launch_app(fields[0].lower())
            return f"درخواست بازکردن برنامه مجاز {result['alias']} به EL_AGENT تحویل شد."
        if command == "/wincancel":
            fields = argument.split()
            if len(fields) != 2 or fields[1] != "CONFIRM":
                return "روش استفاده: /wincancel TASK_ID CONFIRM"
            result = await client.cancel_task(fields[0])
            return f"وظیفه زمان‌بندی‌شده لغو شد: {result['task_id']}"
    except LocalAgentError as exc:
        return f"عملیات EL_AGENT انجام نشد: {exc}"
    return "دستور EL_AGENT شناخته‌شده نیست."
