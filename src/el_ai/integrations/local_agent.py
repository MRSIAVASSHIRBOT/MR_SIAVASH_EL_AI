"""Least-privilege client for the loopback-only Windows companion.

Only authenticated device status, bounded scheduled-task listing, and a
current-account-only read-only process inventory are exposed. No shell, arbitrary
file, screenshot, webcam, microphone, keyboard, mouse, or process-control routes
are available through this integration.
"""
from __future__ import annotations

import hmac
import json
import re
from urllib.parse import urlsplit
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
    if not isinstance(value, str) or not value.strip():
        raise ValueError("EL_AGENT_API_BASE_URL must be an HTTP loopback origin")
    parsed = urlsplit(value.strip())
    try:
        port = parsed.port
    except ValueError as exc:
        raise ValueError("EL_AGENT_API_BASE_URL contains an invalid port") from exc
    if (
        parsed.scheme != "http"
        or (parsed.hostname or "").lower() not in {"127.0.0.1", "localhost", "::1"}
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
    """Store the local API bearer token in the trusted operating-system vault."""
    value = _validate_token(token)
    try:
        store = KeyringCredentialStore()
        store.save(KEYRING_USERNAME, {"token": value})
        record = store.load(KEYRING_USERNAME)
    except SecretStoreError:
        raise LocalAgentError("Trusted operating-system credential storage is unavailable") from None
    if not isinstance(record, dict) or not isinstance(record.get("token"), str):
        raise LocalAgentError("Could not verify the saved EL_AGENT credential")
    if not hmac.compare_digest(record["token"], value):
        raise LocalAgentError("Operating-system credential read-back verification failed")


def load_local_agent_token() -> str | None:
    """Load the local API bearer token without any plaintext fallback."""
    try:
        record = KeyringCredentialStore().load(KEYRING_USERNAME)
    except SecretStoreError:
        raise LocalAgentError("Trusted operating-system credential storage is unavailable") from None
    if record is None:
        return None
    if not isinstance(record, dict):
        raise LocalAgentError("Stored EL_AGENT credential has an invalid format")
    return _validate_token(record.get("token"))


def delete_local_agent_token() -> bool:
    """Remove only the EL_AGENT API token from the operating-system vault."""
    try:
        store = KeyringCredentialStore()
        existing = store.load(KEYRING_USERNAME)
        if existing is None:
            return False
        store.delete(KEYRING_USERNAME)
        return True
    except SecretStoreError:
        raise LocalAgentError("Could not remove the EL_AGENT credential") from None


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
            raise ValueError("EL_AGENT timeout must be between 1 and 15 seconds")
        credential = _validate_token(token) if token is not None else load_local_agent_token()
        if credential is None:
            raise LocalAgentError("EL_AGENT token is not configured; run el-ai agent-token set")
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

    async def _request(self, method: str, path: str) -> dict[str, object]:
        try:
            response = await self._client.request(method, path)
        except httpx.HTTPError:
            raise LocalAgentError("EL_AGENT loopback API is unavailable") from None
        if response.status_code != 200:
            raise LocalAgentError(f"EL_AGENT returned HTTP {response.status_code}")
        content_type = response.headers.get("content-type", "").split(";", 1)[0].strip().lower()
        if content_type != "application/json" or len(response.content) > _MAX_RESPONSE_BYTES:
            raise LocalAgentError("EL_AGENT response content type or size is invalid")
        try:
            data = json.loads(response.content, object_pairs_hook=_unique_json_object)
        except (ValueError, UnicodeDecodeError):
            raise LocalAgentError("EL_AGENT returned invalid JSON") from None
        if not isinstance(data, dict):
            raise LocalAgentError("EL_AGENT response must be a JSON object")
        return data

    async def status(self) -> dict[str, object]:
        """Read and validate the authenticated local device contract."""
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

    async def tasks(self) -> list[dict[str, object]]:
        """Read a bounded list of scheduled allowlisted app-launch tasks."""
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
                or not 1 <= len(run_at) <= 80
                or any(ord(char) < 32 or ord(char) == 127 for char in run_at)
            ):
                raise LocalAgentError("EL_AGENT returned an invalid scheduled-task record")
            tasks.append({
                "task_id": task_id,
                "app_alias": app_alias,
                "status": status,
                "run_at": run_at,
            })
        return tasks

    async def processes(self, limit: int = 15) -> list[dict[str, object]]:
        """Read a bounded process inventory from the authenticated local Agent."""
        if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 50:
            raise LocalAgentError("Requested process inventory limit is invalid")
        data = await self._request("GET", f"/v1/processes?limit={limit}")
        raw_processes = data.get("processes")
        if not isinstance(raw_processes, list) or len(raw_processes) > limit:
            raise LocalAgentError("EL_AGENT returned an invalid process inventory")
        processes: list[dict[str, object]] = []
        for item in raw_processes:
            if not isinstance(item, dict):
                raise LocalAgentError("EL_AGENT returned an invalid process record")
            pid = item.get("pid")
            name = item.get("name")
            memory = item.get("memory_rss_bytes")
            if (
                isinstance(pid, bool) or not isinstance(pid, int) or pid <= 0
                or not isinstance(name, str) or not 1 <= len(name) <= 100
                or any(ord(char) < 32 or ord(char) == 127 for char in name)
                or isinstance(memory, bool) or not isinstance(memory, int)
                or not 0 <= memory <= 2**63 - 1
            ):
                raise LocalAgentError("EL_AGENT returned an invalid process record")
            processes.append({
                "pid": pid,
                "name": name,
                "memory_rss_bytes": memory,
            })
        return processes


async def handle_owner_local_agent_command(
    client: LocalAgentClient | None,
    text: str,
) -> str:
    """Handle only fixed, read-only owner commands; never parse operating-system commands."""
    if client is None:
        return (
            "اتصال محلی EL_AGENT آماده نیست. توکن را با el-ai agent-token set "
            "در خزانه امن ویندوز ذخیره و سرویس EL_AGENT را اجرا کن."
        )
    parts = text.strip().split(maxsplit=1)
    command = parts[0].split("@", 1)[0].lower() if parts else ""
    argument = parts[1].strip() if len(parts) > 1 else ""
    try:
        if command == "/winstatus":
            if argument:
                return "روش استفاده: /winstatus"
            status = await client.status()
            apps = "، ".join(status["supported_apps"]) or "هیچ برنامه‌ای"
            return (
                "وضعیت عامل محلی ویندوز: متصل و پاسخ‌گو\n"
                "سیستم‌عامل: Windows\n"
                "نوع اجرا: محلی\n"
                "دسترسی ورودی شبکه: غیرفعال\n"
                f"برنامه‌های مجاز: {apps}\n"
                "پایش CPU/RAM/Disk در مرحله بعد از پذیرش endpoint امن تله‌متری فعال می‌شود."
            )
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
        if command == "/winprocesses":
            limit = 10
            if argument:
                try:
                    limit = int(argument)
                except ValueError:
                    return "روش استفاده: /winprocesses [1 تا 15]"
                if not 1 <= limit <= 15:
                    return "تعداد باید بین ۱ تا ۱۵ باشد."
            processes = await client.processes(limit=limit)
            if not processes:
                return "در حساب ویندوز فعلی پردازش قابل‌نمایشی پیدا نشد."
            lines = [f"پردازش‌های حساب ویندوز فعلی ({len(processes)} مورد):"]
            for item in processes:
                memory_mb = int(item["memory_rss_bytes"]) / (1024 * 1024)
                lines.append(
                    f"• {item['name']} | PID: {item['pid']} | RAM: {memory_mb:.1f} MB"
                )
            return "\n".join(lines)
    except LocalAgentError:
        return "اتصال EL_AGENT در دسترس نیست یا پاسخ آن معتبر نیست؛ ربات تلگرام همچنان فعال است."
    return "دستور EL_AGENT شناخته‌شده نیست."
