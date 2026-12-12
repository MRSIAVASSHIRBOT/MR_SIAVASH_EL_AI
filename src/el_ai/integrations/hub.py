"""Scoped client for the Hub's dedicated Telegram integration API."""

from __future__ import annotations

import asyncio
import logging
import math
import re
from datetime import UTC, datetime, timedelta
from time import perf_counter
from urllib.parse import urlencode, urlsplit
from uuid import UUID, uuid4

import httpx

from el_ai.config import _is_render_private_network_url
from el_ai.integrations.request_context import current_correlation_id
from el_ai.integrations.secrets import CredentialStore


logger = logging.getLogger("el_ai.hub")
MAX_TELEGRAM_VIDEO_BYTES = 48_000_000
MAX_TELEGRAM_HANDOFF_BYTES = 48_000_000
MAX_HUB_MEDIA_UPLOAD_BYTES = 20_000_000
MAX_HUB_ACCESS_TTL_SECONDS = 15 * 60
MAX_HUB_REFRESH_TTL_SECONDS = 30 * 24 * 60 * 60
ALLOWED_TELEGRAM_SCOPES = frozenset({
    "status:read",
    "tools:read",
    "models:read",
    "tasks:read",
    "tasks:result",
    "tasks:create",
    "tasks:cancel",
    "tasks:manage",
    "memory:search",
    "memory:write",
    "context:assemble",
    "video:read",
    "video:write",
    "video:analyze",
    "video:render",
    "video:cancel",
    "devices:read",
    "devices:run",
    "agents:read",
    "agents:run",
})


def _correlation_headers() -> dict[str, str]:
    """Propagate only a canonical correlation UUID from the current async task."""
    correlation_id = current_correlation_id()
    return {"X-Correlation-ID": correlation_id} if correlation_id is not None else {}

_STATIC_HUB_ROUTES = frozenset({
    "/integrations/telegram/exchange",
    "/integrations/telegram/refresh",
    "/integrations/telegram/status",
    "/integrations/telegram/tools",
    "/integrations/telegram/models",
    "/integrations/telegram/devices",
    "/integrations/telegram/agents",
    "/integrations/telegram/agents/run",
    "/integrations/telegram/agent/plan-preview",
    "/integrations/telegram/agent/work-orders/analyze",
    "/integrations/telegram/agent/plans",
    "/integrations/telegram/tasks",
    "/integrations/telegram/todos",
    "/integrations/telegram/memory",
    "/integrations/telegram/memory/search",
    "/integrations/telegram/context/assemble",
    "/integrations/telegram/memory/dream/preview",
    "/integrations/telegram/memory/validate/preview",
    "/integrations/telegram/video/providers",
    "/integrations/telegram/video/route-preview",
    "/integrations/telegram/video/generations",
    "/integrations/telegram/video/render-drafts",
    "/integrations/telegram/video/render-preflight",
    "/integrations/telegram/video/render-preflight-submit",
    "/integrations/telegram/video/scene-jobs",
    "/integrations/telegram/video/renders",
})


class HubClientError(RuntimeError):
    """Sanitized Hub integration failure with validated support metadata."""

    def __init__(
        self,
        message: str,
        *,
        status_code: int | None = None,
        error_code: str | None = None,
        request_id: str | None = None,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.error_code = error_code
        self.request_id = request_id


def _canonical_request_id(value: object) -> str | None:
    if not isinstance(value, str):
        return None
    try:
        parsed = UUID(value)
    except (ValueError, AttributeError):
        return None
    return value if str(parsed) == value else None


def _hub_error_metadata(response: httpx.Response) -> tuple[str | None, str | None]:
    """Extract only bounded error codes and canonical correlation IDs."""
    error_code: str | None = None
    response_request_id: str | None = None
    try:
        body = response.json()
    except ValueError:
        body = None
    if isinstance(body, dict):
        envelope = body.get("error")
        if isinstance(envelope, dict):
            candidate_code = envelope.get("code")
            if (
                isinstance(candidate_code, str)
                and re.fullmatch(r"[a-z][a-z0-9_]{0,79}", candidate_code)
            ):
                error_code = candidate_code
            response_request_id = _canonical_request_id(envelope.get("request_id"))
    response_request_id = (
        response_request_id
        or _canonical_request_id(response.headers.get("X-Request-ID"))
    )
    return error_code, response_request_id


class HubNotPairedError(HubClientError):
    """Raised when this bot installation has no active paired credential."""


class HubClient:
    @staticmethod
    def _route_template(path: str) -> str:
        path_only = urlsplit(path).path
        if path_only in _STATIC_HUB_ROUTES:
            return path_only
        video_prefix = "/integrations/telegram/video/generations/"
        if path_only.startswith(video_prefix):
            suffix = path_only[len(video_prefix):].split("/")
            if len(suffix) == 1 and suffix[0]:
                return f"{video_prefix}{{generation_id}}"
        scene_prefix = "/integrations/telegram/video/scene-jobs/"
        if path_only.startswith(scene_prefix):
            suffix = path_only[len(scene_prefix):].split("/")
            if len(suffix) == 1 and suffix[0]:
                return f"{scene_prefix}{{job_id}}"
            if len(suffix) == 2 and suffix[0] and suffix[1] == "cancel":
                return f"{scene_prefix}{{job_id}}/cancel"
        handoff_prefix = "/integrations/telegram/video/content-drafts/"
        if path_only.startswith(handoff_prefix):
            suffix = path_only[len(handoff_prefix):].split("/")
            if (
                len(suffix) == 2
                and _canonical_request_id(suffix[0]) is not None
                and suffix[1] == "openmontage-export"
            ):
                return f"{handoff_prefix}{{draft_id}}/openmontage-export"
            if (
                len(suffix) == 2
                and _canonical_request_id(suffix[0]) is not None
                and suffix[1] == "media"
            ):
                return f"{handoff_prefix}{{draft_id}}/media"
        render_prefix = "/integrations/telegram/video/renders/"
        if path_only.startswith(render_prefix):
            suffix = path_only[len(render_prefix):].split("/")
            if len(suffix) == 1 and suffix[0]:
                return f"{render_prefix}{{render_id}}"
            if len(suffix) == 2 and suffix[0] and suffix[1] == "file":
                return f"{render_prefix}{{render_id}}/file"
        memory_prefix = "/integrations/telegram/memory/"
        if path_only.startswith(memory_prefix):
            suffix = path_only[len(memory_prefix):].split("/")
            if len(suffix) == 1 and suffix[0]:
                return f"{memory_prefix}{{memory_id}}"
            if len(suffix) == 2 and suffix[0] and suffix[1] == "approve":
                return f"{memory_prefix}{{memory_id}}/approve"
        agent_plan_prefix = "/integrations/telegram/agent/plans/"
        if path_only.startswith(agent_plan_prefix):
            suffix = path_only[len(agent_plan_prefix):].split("/")
            if (
                len(suffix) == 2
                and suffix[0]
                and suffix[1] in {"bindings", "evidence"}
                and _canonical_request_id(suffix[0]) is not None
            ):
                return f"{agent_plan_prefix}{{plan_id}}/{suffix[1]}"
        todo_prefix = "/integrations/telegram/todos/"
        if path_only.startswith(todo_prefix):
            suffix = path_only[len(todo_prefix):].split("/")
            if len(suffix) == 2 and suffix[0] and suffix[1] in {"complete", "cancel"}:
                return f"{todo_prefix}{{todo_id}}/{suffix[1]}"
        task_prefix = "/integrations/telegram/tasks/"
        if path_only.startswith(task_prefix):
            suffix = path_only[len(task_prefix):].split("/")
            if len(suffix) == 1 and suffix[0]:
                return f"{task_prefix}{{task_id}}"
            if len(suffix) == 2 and suffix[0] and suffix[1] in {
                "cancel", "events", "result"
            }:
                return f"{task_prefix}{{task_id}}/{suffix[1]}"
        device_prefix = "/integrations/telegram/devices/"
        if path_only.startswith(device_prefix):
            suffix = path_only[len(device_prefix):].split("/")
            if len(suffix) == 2 and suffix[0] and suffix[1] == "app-launch":
                try:
                    UUID(suffix[0])
                except ValueError:
                    return "unknown"
                return f"{device_prefix}{{device_id}}/app-launch"
            if (
                len(suffix) == 3
                and suffix[0]
                and suffix[1] == "tasks"
                and suffix[2]
            ):
                try:
                    UUID(suffix[0])
                    UUID(suffix[2])
                except ValueError:
                    return "unknown"
                return f"{device_prefix}{{device_id}}/tasks/{{task_id}}"
        return "unknown"

    @staticmethod
    def _log_request(
        request_id: str,
        method: str,
        path: str,
        status_code: int | None,
        outcome: str,
        duration_ms: float = 0.0,
    ) -> None:
        route_template = HubClient._route_template(path)
        correlation_id = current_correlation_id() or request_id
        logger.info(
            "hub_request_completed request_id=%s correlation_id=%s "
            "method=%s route_template=%s status_code=%s outcome=%s duration_ms=%.3f",
            request_id,
            correlation_id,
            method,
            route_template,
            status_code,
            outcome,
            duration_ms,
            extra={
                "request_id": request_id,
                "correlation_id": correlation_id,
                "method": method,
                "route_template": route_template,
                "status_code": status_code,
                "outcome": outcome,
                "duration_ms": duration_ms,
            },
        )

    def __init__(
        self,
        base_url: str,
        client_id: str,
        credential_store: CredentialStore,
        *,
        timeout_seconds: float = 8.0,
        transport: httpx.AsyncBaseTransport | None = None,
        allow_remote: bool = False,
        allow_render_private_network: bool = False,
    ) -> None:
        parsed = urlsplit(base_url)
        if (
            parsed.scheme not in {"http", "https"}
            or not parsed.hostname
            or parsed.username is not None
            or parsed.password is not None
            or parsed.query
            or parsed.fragment
        ):
            raise ValueError("Hub API URL must be a clean HTTP(S) base URL")
        is_loopback = parsed.hostname in {"127.0.0.1", "localhost", "::1"}
        is_render_private = _is_render_private_network_url(base_url)
        if (
            not is_loopback
            and not (parsed.scheme == "https" and allow_remote)
            and not (is_render_private and allow_render_private_network)
        ):
            raise ValueError(
                "Remote Hub URLs require HTTPS and explicit opt-in, or an explicitly allowed Render private host"
            )
        self.client_id = client_id
        self._store = credential_store
        self._refresh_lock = asyncio.Lock()
        self._client = httpx.AsyncClient(
            base_url=base_url.rstrip("/") + "/",
            timeout=httpx.Timeout(timeout_seconds),
            follow_redirects=False,
            transport=transport,
        )

    async def _request(self, method: str, path: str, payload: dict[str, object]) -> dict[str, object]:
        request_id = str(uuid4())
        started_at = perf_counter()
        status_code: int | None = None
        response_status_code: int | None = None
        failed = False
        result: dict[str, object] | None = None
        error_code: str | None = None
        response_request_id: str | None = None
        try:
            headers = {"X-Request-ID": request_id, **_correlation_headers()}
            response = await self._client.request(
                method,
                path.lstrip("/"),
                json=payload,
                headers=headers,
            )
            response_status_code = response.status_code
            response.raise_for_status()
            result = response.json()
        except httpx.HTTPStatusError as exc:
            status_code = exc.response.status_code
            error_code, response_request_id = _hub_error_metadata(exc.response)
        except (httpx.HTTPError, ValueError):
            failed = True
        outcome = (
            "http_error"
            if status_code is not None and status_code >= 400
            else "request_failed"
            if failed
            else "invalid_response"
            if not isinstance(result, dict)
            else "success"
        )
        duration_ms = round(max(0.0, (perf_counter() - started_at) * 1000), 3)
        self._log_request(
            request_id, method, path, response_status_code or status_code, outcome, duration_ms
        )
        if status_code is not None:
            raise HubClientError(
                f"Hub rejected the request (HTTP {status_code})",
                status_code=status_code,
                error_code=error_code,
                request_id=response_request_id or request_id,
            )
        if failed:
            raise HubClientError("Hub API request failed", request_id=request_id)
        if not isinstance(result, dict):
            raise HubClientError("Hub returned an invalid response", request_id=request_id)
        return result

    @staticmethod
    def _expiry(seconds: object) -> str:
        # bool is an int subclass in Python; accepting True here would turn a
        # malformed server response into a one-second credential lifetime.
        if type(seconds) is not int or seconds < 1:
            raise HubClientError("Hub returned an invalid credential lifetime")
        try:
            deadline = datetime.now(UTC) + timedelta(seconds=seconds)
        except (OverflowError, ValueError):
            raise HubClientError("Hub returned an invalid credential lifetime") from None
        return deadline.isoformat()

    async def pair(self, pairing_code: str, telegram_user_id: int) -> dict[str, object]:
        result = await self._request(
            "POST",
            "/integrations/telegram/exchange",
            {
                "pairing_code": pairing_code,
                "telegram_user_id": telegram_user_id,
                "client_id": self.client_id,
            },
        )
        if result.get("client_id") != self.client_id:
            raise HubClientError("Hub pairing response is bound to a different client")
        access_token = result.get("access_token")
        refresh_token = result.get("refresh_token")
        scopes = result.get("scopes")
        access_ttl = result.get("expires_in")
        refresh_ttl = result.get("refresh_expires_in")
        if (
            not isinstance(access_token, str)
            or not access_token
            or not isinstance(refresh_token, str)
            or not refresh_token
            or access_token == refresh_token
        ):
            raise HubClientError("Hub did not issue the expected scoped credentials")
        if (
            type(access_ttl) is not int
            or not 1 <= access_ttl <= MAX_HUB_ACCESS_TTL_SECONDS
            or type(refresh_ttl) is not int
            or not 1 <= refresh_ttl <= MAX_HUB_REFRESH_TTL_SECONDS
        ):
            raise HubClientError("Hub returned a credential lifetime outside the pairing contract")
        if (
            not isinstance(scopes, list)
            or not scopes
            or len(scopes) > len(ALLOWED_TELEGRAM_SCOPES)
            or any(not isinstance(scope, str) for scope in scopes)
            or len(set(scopes)) != len(scopes)
            or not set(scopes).issubset(ALLOWED_TELEGRAM_SCOPES)
        ):
            raise HubClientError("Hub returned an invalid Telegram scope allowlist")
        credentials = {
            "access_token": access_token,
            "access_expires_at": self._expiry(access_ttl),
            "refresh_token": refresh_token,
            "refresh_expires_at": self._expiry(refresh_ttl),
            "scopes": sorted(scopes),
        }
        try:
            self._store.save(self.client_id, credentials)
        except Exception as exc:
            raise HubClientError("Could not store Hub credentials in the operating-system vault") from exc
        return {"client_id": self.client_id, "scopes": credentials["scopes"]}

    async def _access_token(self, telegram_user_id: int) -> str:
        # Refresh-token rotation is single-use. Serialize refreshes and reload
        # credentials after acquiring the lock so concurrent callers reuse the
        # token produced by the first successful refresh.
        async with self._refresh_lock:
            try:
                credentials = self._store.load(self.client_id)
            except Exception as exc:
                raise HubClientError("Could not read Hub credentials from the operating-system vault") from exc
            if credentials is None:
                raise HubNotPairedError("This EL_AI installation is not paired with the Hub")
            access_token = credentials.get("access_token")
            access_expiry = credentials.get("access_expires_at")
            refresh_token = credentials.get("refresh_token")
            refresh_expiry = credentials.get("refresh_expires_at")
            if not all(isinstance(value, str) for value in (
                access_token, access_expiry, refresh_token, refresh_expiry
            )):
                raise HubClientError("Stored Hub credentials are incomplete")
            now = datetime.now(UTC)
            try:
                access_deadline = datetime.fromisoformat(access_expiry)
                refresh_deadline = datetime.fromisoformat(refresh_expiry)
            except ValueError as exc:
                raise HubClientError("Stored Hub credential expiry is invalid") from exc
            if access_deadline.tzinfo is None or refresh_deadline.tzinfo is None:
                raise HubClientError("Stored Hub credential expiry must be timezone-aware")
            if access_deadline > now + timedelta(seconds=30):
                return access_token
            if refresh_deadline <= now:
                try:
                    self._store.delete(self.client_id)
                except Exception as exc:
                    raise HubClientError("Expired Hub credentials could not be removed from secure storage") from exc
                raise HubNotPairedError("Hub pairing expired; pair this installation again")
            try:
                refreshed = await self._request(
                    "POST",
                    "/integrations/telegram/refresh",
                    {"refresh_token": refresh_token, "telegram_user_id": telegram_user_id},
                )
            except HubClientError as exc:
                if exc.status_code in {401, 403}:
                    try:
                        self._store.delete(self.client_id)
                    except Exception as store_exc:
                        raise HubClientError("Hub credential revocation could not be synchronized") from store_exc
                    raise HubNotPairedError("Hub pairing was revoked or is no longer valid") from exc
                raise
            new_access = refreshed.get("access_token")
            new_refresh = refreshed.get("refresh_token")
            access_ttl = refreshed.get("expires_in")
            refresh_ttl = refreshed.get("refresh_expires_in")
            refreshed_client_id = refreshed.get("client_id")
            refreshed_scopes = refreshed.get("scopes")
            valid_scopes = (
                isinstance(refreshed_scopes, list)
                and len(refreshed_scopes) <= len(ALLOWED_TELEGRAM_SCOPES)
                and all(isinstance(scope, str) for scope in refreshed_scopes)
                and len(set(refreshed_scopes)) == len(refreshed_scopes)
                and set(refreshed_scopes).issubset(ALLOWED_TELEGRAM_SCOPES)
            )
            valid_response = (
                isinstance(new_access, str)
                and bool(new_access)
                and isinstance(new_refresh, str)
                and bool(new_refresh)
                and new_access != new_refresh
                and new_access != refresh_token
                and new_refresh != refresh_token
                and refreshed_client_id == self.client_id
                and type(access_ttl) is int
                and 1 <= access_ttl <= MAX_HUB_ACCESS_TTL_SECONDS
                and type(refresh_ttl) is int
                and 1 <= refresh_ttl <= MAX_HUB_REFRESH_TTL_SECONDS
                and valid_scopes
            )
            if not valid_response:
                try:
                    # The Hub rotates refresh tokens before returning. If its
                    # response violates the contract, the previous token may
                    # already be spent; discard it rather than retrying stale
                    # credentials indefinitely.
                    self._store.delete(self.client_id)
                except Exception as store_exc:
                    raise HubClientError(
                        "Invalid Hub refresh response; stale credentials could not be removed"
                    ) from store_exc
                raise HubClientError("Hub returned an invalid rotated credential response")
            credentials["access_token"] = new_access
            credentials["access_expires_at"] = self._expiry(access_ttl)
            credentials["refresh_token"] = new_refresh
            credentials["refresh_expires_at"] = self._expiry(refresh_ttl)
            credentials["scopes"] = sorted(refreshed_scopes)
            try:
                self._store.save(self.client_id, credentials)
            except Exception as exc:
                try:
                    self._store.delete(self.client_id)
                except Exception:
                    pass
                raise HubClientError(
                    "Could not safely persist rotated Hub credentials; local credentials were discarded"
                ) from exc
            return new_access

    async def _authorized(
        self, method: str, path: str, telegram_user_id: int,
        payload: dict[str, object] | None = None,
        idempotency_key: str | None = None,
    ) -> dict[str, object]:
        request_id = str(uuid4())

        async def send(token: str) -> dict[str, object]:
            started_at = perf_counter()
            headers = {
                "Authorization": f"Bearer {token}",
                "X-Telegram-User-Id": str(telegram_user_id),
                "X-Request-ID": request_id,
                **_correlation_headers(),
            }
            if idempotency_key is not None:
                headers["Idempotency-Key"] = idempotency_key
            status_code: int | None = None
            response_status_code: int | None = None
            failed = False
            result: dict[str, object] | None = None
            error_code: str | None = None
            response_request_id: str | None = None
            try:
                request_kwargs = {"headers": headers}
                if payload is not None:
                    request_kwargs["json"] = payload
                response = await self._client.request(
                    method, path.lstrip("/"), **request_kwargs
                )
                response_status_code = response.status_code
                response.raise_for_status()
                result = response.json()
            except httpx.HTTPStatusError as exc:
                status_code = exc.response.status_code
                error_code, response_request_id = _hub_error_metadata(exc.response)
            except (httpx.HTTPError, ValueError):
                failed = True
            outcome = (
                "http_error"
                if status_code is not None and status_code >= 400
                else "request_failed"
                if failed
                else "invalid_response"
                if not isinstance(result, dict)
                else "success"
            )
            duration_ms = round(max(0.0, (perf_counter() - started_at) * 1000), 3)
            self._log_request(
                request_id, method, path, response_status_code or status_code, outcome, duration_ms
            )
            if status_code is not None:
                raise HubClientError(
                    f"Hub rejected the request (HTTP {status_code})",
                    status_code=status_code,
                    error_code=error_code,
                    request_id=response_request_id or request_id,
                )
            if failed:
                raise HubClientError("Hub API request failed", request_id=request_id)
            if not isinstance(result, dict):
                raise HubClientError("Hub returned an invalid response", request_id=request_id)
            return result

        token = await self._access_token(telegram_user_id)
        try:
            return await send(token)
        except HubClientError as exc:
            if exc.status_code != 401:
                raise
            try:
                credentials = self._store.load(self.client_id)
                if credentials is None:
                    raise HubNotPairedError("Hub pairing is no longer available")
                # Another concurrent request may already have refreshed this
                # credential. Do not expire the newer token or rotate twice.
                if credentials.get("access_token") == token:
                    credentials["access_expires_at"] = (
                        datetime.now(UTC) - timedelta(seconds=1)
                    ).isoformat()
                    self._store.save(self.client_id, credentials)
            except HubClientError:
                raise
            except Exception as store_exc:
                raise HubClientError("Could not refresh credentials from the OS vault") from store_exc
            refreshed_token = await self._access_token(telegram_user_id)
            return await send(refreshed_token)



    async def _authorized_upload(
        self,
        path: str,
        telegram_user_id: int,
        content: bytes,
        *,
        filename: str,
        media_type: str,
        idempotency_key: str,
    ) -> dict[str, object]:
        """Upload one bounded binary payload using the paired owner's scoped token."""
        request_id = str(uuid4())

        async def send(token: str) -> dict[str, object]:
            started_at = perf_counter()
            headers = {
                "Authorization": f"Bearer {token}",
                "X-Telegram-User-Id": str(telegram_user_id),
                "X-Request-ID": request_id,
                "Content-Type": media_type,
                "X-File-Name": filename,
                "Idempotency-Key": idempotency_key,
                **_correlation_headers(),
            }
            response_status_code: int | None = None
            try:
                response = await self._client.request(
                    "POST",
                    path.lstrip("/"),
                    headers=headers,
                    content=content,
                )
                response_status_code = response.status_code
                response.raise_for_status()
                result = response.json()
            except httpx.HTTPStatusError as exc:
                status_code = exc.response.status_code
                error_code, response_request_id = _hub_error_metadata(exc.response)
                self._log_request(
                    request_id, "POST", path, status_code, "http_error",
                    duration_ms=round(max(0.0, (perf_counter() - started_at) * 1000), 3),
                )
                raise HubClientError(
                    f"Hub rejected the request (HTTP {status_code})",
                    status_code=status_code,
                    error_code=error_code,
                    request_id=response_request_id or request_id,
                ) from None
            except (httpx.HTTPError, ValueError):
                self._log_request(
                    request_id, "POST", path, response_status_code, "request_failed",
                    duration_ms=round(max(0.0, (perf_counter() - started_at) * 1000), 3),
                )
                raise HubClientError("Hub media upload failed", request_id=request_id) from None

            if not isinstance(result, dict):
                self._log_request(
                    request_id, "POST", path, response_status_code, "invalid_response",
                    duration_ms=round(max(0.0, (perf_counter() - started_at) * 1000), 3),
                )
                raise HubClientError("Hub returned an invalid media upload response", request_id=request_id)
            self._log_request(
                request_id, "POST", path, response_status_code, "success",
                duration_ms=round(max(0.0, (perf_counter() - started_at) * 1000), 3),
            )
            return result

        token = await self._access_token(telegram_user_id)
        try:
            return await send(token)
        except HubClientError as exc:
            if exc.status_code != 401:
                raise
            try:
                credentials = self._store.load(self.client_id)
                if credentials is None:
                    raise HubNotPairedError("Hub pairing is no longer available")
                if credentials.get("access_token") == token:
                    credentials["access_expires_at"] = (
                        datetime.now(UTC) - timedelta(seconds=1)
                    ).isoformat()
                    self._store.save(self.client_id, credentials)
            except HubClientError:
                raise
            except Exception as store_exc:
                raise HubClientError("Could not refresh credentials from the OS vault") from store_exc
            refreshed_token = await self._access_token(telegram_user_id)
            return await send(refreshed_token)

    async def _authorized_download(
        self,
        path: str,
        telegram_user_id: int,
        *,
        max_bytes: int,
        expected_content_type: str = "video/mp4",
        signature: bytes = b"ftyp",
        signature_offset: int = 4,
        file_label: str = "Video",
    ) -> bytes:
        request_id = str(uuid4())

        async def send(token: str) -> bytes:
            started_at = perf_counter()
            headers = {
                "Authorization": f"Bearer {token}",
                "X-Telegram-User-Id": str(telegram_user_id),
                "X-Request-ID": request_id,
                **_correlation_headers(),
            }
            response_status_code: int | None = None
            try:
                async with self._client.stream(
                    "GET", path.lstrip("/"), headers=headers
                ) as response:
                    response_status_code = response.status_code
                    response.raise_for_status()
                    content_type = response.headers.get("content-type", "").split(";", 1)[0].strip().lower()
                    if content_type != expected_content_type:
                        self._log_request(request_id, "GET", path, response_status_code, "invalid_response", duration_ms=round(max(0.0, (perf_counter() - started_at) * 1000), 3))
                        raise HubClientError("Hub returned an invalid file response", status_code=502)
                    content_length = response.headers.get("content-length")
                    if content_length is not None:
                        if not content_length.isdecimal():
                            self._log_request(request_id, "GET", path, response_status_code, "invalid_response", duration_ms=round(max(0.0, (perf_counter() - started_at) * 1000), 3))
                            raise HubClientError("Hub returned an invalid file size", status_code=502)
                        if int(content_length) > max_bytes:
                            self._log_request(request_id, "GET", path, response_status_code, "http_error", duration_ms=round(max(0.0, (perf_counter() - started_at) * 1000), 3))
                            raise HubClientError(f"{file_label} exceeds the Telegram upload limit", status_code=413)
                    data = bytearray()
                    async for chunk in response.aiter_bytes():
                        if len(data) + len(chunk) > max_bytes:
                            self._log_request(request_id, "GET", path, response_status_code, "http_error", duration_ms=round(max(0.0, (perf_counter() - started_at) * 1000), 3))
                            raise HubClientError(f"{file_label} exceeds the Telegram upload limit", status_code=413)
                        data.extend(chunk)
            except httpx.HTTPStatusError as exc:
                status_code = exc.response.status_code
                self._log_request(request_id, "GET", path, status_code, "http_error", duration_ms=round(max(0.0, (perf_counter() - started_at) * 1000), 3))
                raise HubClientError(
                    f"Hub rejected the request (HTTP {status_code})",
                    status_code=status_code,
                ) from None
            except HubClientError:
                raise
            except httpx.HTTPError:
                self._log_request(request_id, "GET", path, response_status_code, "request_failed", duration_ms=round(max(0.0, (perf_counter() - started_at) * 1000), 3))
                raise HubClientError("Hub file download failed") from None

            if (
                len(data) < signature_offset + len(signature)
                or data[signature_offset:signature_offset + len(signature)] != signature
            ):
                self._log_request(request_id, "GET", path, response_status_code, "invalid_response", duration_ms=round(max(0.0, (perf_counter() - started_at) * 1000), 3))
                raise HubClientError("Hub returned an invalid file signature", status_code=502)
            self._log_request(request_id, "GET", path, response_status_code, "success", duration_ms=round(max(0.0, (perf_counter() - started_at) * 1000), 3))
            return bytes(data)

        token = await self._access_token(telegram_user_id)
        try:
            return await send(token)
        except HubClientError as exc:
            if exc.status_code != 401:
                raise
            try:
                credentials = self._store.load(self.client_id)
                if credentials is None:
                    raise HubNotPairedError("Hub pairing is no longer available")
                if credentials.get("access_token") == token:
                    credentials["access_expires_at"] = (
                        datetime.now(UTC) - timedelta(seconds=1)
                    ).isoformat()
                    self._store.save(self.client_id, credentials)
            except HubClientError:
                raise
            except Exception as store_exc:
                raise HubClientError("Could not refresh credentials from the OS vault") from store_exc
            refreshed_token = await self._access_token(telegram_user_id)
            return await send(refreshed_token)

    async def status(self, telegram_user_id: int) -> dict[str, object]:
        return await self._authorized(
            "GET", "/integrations/telegram/status", telegram_user_id
        )

    async def list_tools(self, telegram_user_id: int) -> dict[str, object]:
        """Read the non-secret Hub tool catalog through the explicit tools:read scope."""
        return await self._authorized(
            "GET", "/integrations/telegram/tools", telegram_user_id
        )

    async def list_models(self, telegram_user_id: int) -> dict[str, object]:
        """Read configured model/provider descriptors through the models:read scope."""
        return await self._authorized(
            "GET", "/integrations/telegram/models", telegram_user_id
        )

    async def list_devices(self, telegram_user_id: int) -> dict[str, object]:
        """Read only the owner's device metadata through the separately scoped Hub API."""
        return await self._authorized(
            "GET", "/integrations/telegram/devices", telegram_user_id
        )

    async def list_agents(self, telegram_user_id: int) -> dict[str, object]:
        """Read frozen specialist metadata; this does not authorize an Agent run."""
        return await self._authorized(
            "GET", "/integrations/telegram/agents", telegram_user_id
        )

    async def run_agent(
        self,
        telegram_user_id: int,
        goal: str,
        *,
        context_query: str | None = None,
        include_memory: bool = False,
        include_knowledge: bool = False,
        knowledge_freshness_policy: str = "include_all",
        max_turns: int = 3,
        max_output_tokens: int = 384,
        max_runtime_seconds: int = 20,
        max_total_output_tokens: int = 1_024,
    ) -> dict[str, object]:
        """Run the separately scoped, bounded local-only Agent API."""
        if not isinstance(goal, str) or not goal.strip() or len(goal) > 1_000:
            raise ValueError("Agent goal must contain 1 to 1000 characters")
        if context_query is not None and (
            not isinstance(context_query, str) or not context_query.strip()
            or len(context_query) > 200
        ):
            raise ValueError("Agent context query must contain 1 to 200 characters")
        if type(include_memory) is not bool or type(include_knowledge) is not bool:
            raise ValueError("Agent context flags must be booleans")
        if (
            not isinstance(knowledge_freshness_policy, str)
            or knowledge_freshness_policy not in {"include_all", "owner_reviewed_current_only"}
        ):
            raise ValueError("Unsupported knowledge freshness policy")
        if type(max_turns) is not int or not 1 <= max_turns <= 3:
            raise ValueError("Agent turn limit must be between 1 and 3")
        if type(max_output_tokens) is not int or not 1 <= max_output_tokens <= 512:
            raise ValueError("Agent output token limit must be between 1 and 512")
        if type(max_runtime_seconds) is not int or not 1 <= max_runtime_seconds <= 30:
            raise ValueError("Agent runtime limit must be between 1 and 30 seconds")
        if type(max_total_output_tokens) is not int or not 1 <= max_total_output_tokens <= 1_536:
            raise ValueError("Agent total output token limit must be between 1 and 1536")
        payload = {
            "goal": goal.strip(),
            "context_query": context_query.strip() if context_query is not None else None,
            "include_memory": include_memory,
            "include_knowledge": include_knowledge,
            "knowledge_freshness_policy": knowledge_freshness_policy,
            "max_turns": max_turns,
            "max_output_tokens": max_output_tokens,
            "max_runtime_seconds": max_runtime_seconds,
            "max_total_output_tokens": max_total_output_tokens,
        }
        return await self._authorized(
            "POST", "/integrations/telegram/agents/run", telegram_user_id, payload
        )

    async def submit_device_app_launch(
        self,
        telegram_user_id: int,
        device_id: str,
        app: str,
        idempotency_key: str,
    ) -> dict[str, object]:
        """Queue one supported device app launch; the device remains execution authority."""
        try:
            canonical_device_id = str(UUID(device_id))
            canonical_idempotency_key = str(UUID(idempotency_key))
        except (ValueError, TypeError, AttributeError) as exc:
            raise ValueError("Device and idempotency identifiers must be canonical UUIDs") from exc
        allowed_apps = {"notepad", "calculator", "explorer", "browser", "chatgpt"}
        if not isinstance(app, str) or app not in allowed_apps:
            raise ValueError("Unsupported device application alias")
        return await self._authorized(
            "POST",
            f"/integrations/telegram/devices/{canonical_device_id}/app-launch",
            telegram_user_id,
            {"app": app, "idempotency_key": canonical_idempotency_key},
        )

    async def get_device_task(
        self, telegram_user_id: int, device_id: str, task_id: str
    ) -> dict[str, object]:
        """Read metadata for one device task belonging to the paired owner."""
        try:
            canonical_device_id = str(UUID(device_id))
            canonical_task_id = str(UUID(task_id))
        except (ValueError, TypeError, AttributeError) as exc:
            raise ValueError("Device and task identifiers must be UUIDs") from exc
        return await self._authorized(
            "GET",
            f"/integrations/telegram/devices/{canonical_device_id}/tasks/{canonical_task_id}",
            telegram_user_id,
        )

    async def get_task(self, telegram_user_id: int, task_id: str) -> dict[str, object]:
        """Fetch one task through the paired client's existing tasks:read scope."""
        canonical_id = str(UUID(task_id))
        return await self._authorized(
            "GET",
            f"/integrations/telegram/tasks/{canonical_id}",
            telegram_user_id,
        )

    async def get_task_result(self, telegram_user_id: int, task_id: str) -> dict[str, object]:
        """Fetch the bounded terminal result for this paired client's own task."""
        canonical_id = str(UUID(task_id))
        return await self._authorized(
            "GET",
            f"/integrations/telegram/tasks/{canonical_id}/result",
            telegram_user_id,
        )

    async def cancel_task(self, telegram_user_id: int, task_id: str) -> dict[str, object]:
        """Cancel only a queued or approval-waiting task owned by this paired client."""
        canonical_id = str(UUID(task_id))
        return await self._authorized(
            "POST",
            f"/integrations/telegram/tasks/{canonical_id}/cancel",
            telegram_user_id,
            {},
        )

    async def list_tasks(
        self,
        telegram_user_id: int,
        *,
        cursor: str | None = None,
        limit: int = 20,
        status: str | None = None,
    ) -> dict[str, object]:
        """List one bounded, optionally status-filtered page for this paired client."""
        if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 50:
            raise ValueError("Task page limit must be between 1 and 50")
        params: dict[str, str | int] = {"limit": limit}
        if status is not None:
            allowed_statuses = {
                "queued", "running", "waiting_approval", "succeeded",
                "failed", "cancelled", "rejected",
            }
            if not isinstance(status, str) or status not in allowed_statuses:
                raise ValueError("Invalid task status filter")
            params["status"] = status
        if cursor is not None:
            if (
                not isinstance(cursor, str)
                or not cursor
                or len(cursor) > 512
                or not cursor.isascii()
                or not cursor.replace("_", "").replace("-", "").isalnum()
            ):
                raise ValueError("Invalid task page cursor")
            params["cursor"] = cursor
        return await self._authorized(
            "GET",
            f"/integrations/telegram/tasks?{urlencode(params)}",
            telegram_user_id,
        )

    async def get_task_history(
        self,
        telegram_user_id: int,
        task_id: str,
        *,
        limit: int = 20,
        cursor: str | None = None,
    ) -> dict[str, object]:
        """Fetch one stable, bounded audit page for this paired client's task."""
        canonical_id = str(UUID(task_id))
        if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 50:
            raise ValueError("Task history limit must be between 1 and 50")
        if cursor is not None and (
            not isinstance(cursor, str)
            or not 1 <= len(cursor) <= 512
            or any(character not in "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_" for character in cursor)
        ):
            raise ValueError("Task history cursor is invalid")
        params = {"limit": limit}
        if cursor is not None:
            params["cursor"] = cursor
        return await self._authorized(
            "GET",
            f"/integrations/telegram/tasks/{canonical_id}/events?{urlencode(params)}",
            telegram_user_id,
        )

    async def list_video_providers(self, telegram_user_id: int) -> dict[str, object]:
        """Read the non-secret video provider catalog through video:read."""
        return await self._authorized(
            "GET", "/integrations/telegram/video/providers", telegram_user_id
        )

    async def preview_video_route(
        self,
        telegram_user_id: int,
        *,
        duration_seconds: int,
        aspect_ratio: str,
        resolution: str = "720p",
        remote_processing_approved: bool = False,
        remote_spend_approved: bool = False,
        max_remote_cost_usd: float = 0.0,
    ) -> dict[str, object]:
        """Request a read-only local-first route preview through video:read."""
        if (
            isinstance(duration_seconds, bool)
            or not isinstance(duration_seconds, int)
            or not 3 <= duration_seconds <= 60
        ):
            raise ValueError("Video route preview duration must be between 3 and 60 seconds")
        if not isinstance(aspect_ratio, str) or aspect_ratio not in {"9:16", "16:9", "1:1", "4:5"}:
            raise ValueError("Unsupported video route preview aspect ratio")
        if not isinstance(resolution, str) or resolution not in {"720p", "1080p"}:
            raise ValueError("Unsupported video route preview resolution")
        if (
            not isinstance(remote_processing_approved, bool)
            or not isinstance(remote_spend_approved, bool)
        ):
            raise ValueError("Remote consent values must be booleans")
        if (
            isinstance(max_remote_cost_usd, bool)
            or not isinstance(max_remote_cost_usd, (int, float))
            or not math.isfinite(float(max_remote_cost_usd))
            or not 0 <= float(max_remote_cost_usd) <= 10_000
        ):
            raise ValueError("Remote cost cap must be finite and between 0 and 10000 USD")
        return await self._authorized(
            "POST",
            "/integrations/telegram/video/route-preview",
            telegram_user_id,
            {
                "duration_seconds": duration_seconds,
                "aspect_ratio": aspect_ratio,
                "resolution": resolution,
                "remote_processing_approved": remote_processing_approved,
                "remote_spend_approved": remote_spend_approved,
                "max_remote_cost_usd": float(max_remote_cost_usd),
            },
        )

    async def list_video_generations(
        self,
        telegram_user_id: int,
        *,
        cursor: str | None = None,
        limit: int = 10,
    ) -> dict[str, object]:
        """List one bounded owner-scoped video generation page."""
        if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 20:
            raise ValueError("Video generation page limit must be between 1 and 20")
        params: dict[str, str | int] = {"limit": limit}
        if cursor is not None:
            if (
                not isinstance(cursor, str)
                or not cursor
                or len(cursor) > 512
                or not cursor.isascii()
                or not cursor.replace("_", "").replace("-", "").isalnum()
            ):
                raise ValueError("Invalid video generation page cursor")
            params["cursor"] = cursor
        return await self._authorized(
            "GET",
            f"/integrations/telegram/video/generations?{urlencode(params)}",
            telegram_user_id,
        )

    async def get_video_generation(
        self, telegram_user_id: int, generation_id: str
    ) -> dict[str, object]:
        """Fetch one generation status through the paired owner's video:read scope."""
        canonical_id = str(UUID(generation_id))
        return await self._authorized(
            "GET",
            f"/integrations/telegram/video/generations/{canonical_id}",
            telegram_user_id,
        )

    async def cancel_video_generation(
        self, telegram_user_id: int, generation_id: str
    ) -> dict[str, object]:
        """Cancel only prepared or queued generation work before provider submission."""
        canonical_id = str(UUID(generation_id))
        return await self._authorized(
            "DELETE",
            f"/integrations/telegram/video/generations/{canonical_id}",
            telegram_user_id,
        )

    async def list_video_render_drafts(
        self, telegram_user_id: int, analysis_id: str
    ) -> dict[str, object]:
        """List bounded owner-scoped prepared timeline drafts through video:read."""
        canonical_id = str(UUID(analysis_id))
        return await self._authorized(
            "GET",
            f"/integrations/telegram/video/render-drafts?{urlencode({'analysis_id': canonical_id})}",
            telegram_user_id,
        )


    async def preflight_video_render(
        self, telegram_user_id: int, draft_id: str
    ) -> dict[str, object]:
        """Inspect local render readiness through video:read without creating a job."""
        canonical_id = str(UUID(draft_id))
        return await self._authorized(
            "GET",
            f"/integrations/telegram/video/render-preflight?{urlencode({'draft_id': canonical_id})}",
            telegram_user_id,
        )


    async def preflight_video_render_for_submit(
        self, telegram_user_id: int, draft_id: str
    ) -> dict[str, object]:
        """Check render prerequisites using the same video:render scope as submission."""
        canonical_id = str(UUID(draft_id))
        return await self._authorized(
            "GET",
            f"/integrations/telegram/video/render-preflight-submit?{urlencode({'draft_id': canonical_id})}",
            telegram_user_id,
        )

    async def submit_video_render(
        self,
        telegram_user_id: int,
        draft_id: str,
        *,
        idempotency_key: str,
    ) -> dict[str, object]:
        """Submit a local deterministic FFmpeg render through the explicit video:render scope."""
        canonical_id = str(UUID(draft_id))
        if (
            not isinstance(idempotency_key, str)
            or not idempotency_key.strip()
            or len(idempotency_key) > 255
            or "\r" in idempotency_key
            or "\n" in idempotency_key
        ):
            raise ValueError("Video render idempotency key must contain 1 to 255 safe characters")
        return await self._authorized(
            "POST",
            "/integrations/telegram/video/renders",
            telegram_user_id,
            {"draft_id": canonical_id},
            idempotency_key=idempotency_key.strip(),
        )

    async def get_video_render(
        self, telegram_user_id: int, render_id: str
    ) -> dict[str, object]:
        """Read one owner-scoped deterministic render through video:read."""
        canonical_id = str(UUID(render_id))
        return await self._authorized(
            "GET",
            f"/integrations/telegram/video/renders/{canonical_id}",
            telegram_user_id,
        )


    async def list_video_renders(
        self,
        telegram_user_id: int,
        *,
        limit: int = 10,
        cursor: str | None = None,
    ) -> dict[str, object]:
        """List one bounded owner-scoped page of deterministic local renders."""
        if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 20:
            raise ValueError("Video render page limit must be between 1 and 20")
        params: dict[str, str | int] = {"limit": limit}
        if cursor is not None:
            if (
                not isinstance(cursor, str)
                or not cursor
                or len(cursor) > 512
                or not cursor.isascii()
                or not cursor.replace("_", "").replace("-", "").isalnum()
            ):
                raise ValueError("Invalid video render page cursor")
            params["cursor"] = cursor
        return await self._authorized(
            "GET",
            f"/integrations/telegram/video/renders?{urlencode(params)}",
            telegram_user_id,
        )

    async def download_video_render(
        self, telegram_user_id: int, render_id: str
    ) -> bytes:
        """Download one completed owner-scoped MP4 for explicit Telegram delivery."""
        canonical_id = str(UUID(render_id))
        return await self._authorized_download(
            f"/integrations/telegram/video/renders/{canonical_id}/file",
            telegram_user_id,
            max_bytes=MAX_TELEGRAM_VIDEO_BYTES,
        )

    async def download_openmontage_handoff(
        self, telegram_user_id: int, draft_id: str
    ) -> bytes:
        """Download one owner-scoped OpenMontage handoff ZIP through video:read."""
        canonical_id = str(UUID(draft_id))
        return await self._authorized_download(
            f"/integrations/telegram/video/content-drafts/{canonical_id}/openmontage-export",
            telegram_user_id,
            max_bytes=MAX_TELEGRAM_HANDOFF_BYTES,
            expected_content_type="application/zip",
            signature=b"PK" + bytes((3, 4)),
            signature_offset=0,
            file_label="OpenMontage handoff",
        )


    async def upload_openmontage_media(
        self,
        telegram_user_id: int,
        draft_id: str,
        content: bytes,
        *,
        idempotency_key: str,
    ) -> dict[str, object]:
        """Attach one validated OpenMontage MP4 to an eligible Telegram content draft."""
        canonical_id = str(UUID(draft_id))
        if (
            not isinstance(content, bytes)
            or not 1 <= len(content) <= MAX_HUB_MEDIA_UPLOAD_BYTES
        ):
            raise ValueError("OpenMontage MP4 must be non-empty and no larger than 20 MB")
        if len(content) < 12 or content[4:8] != b"ftyp":
            raise ValueError("OpenMontage payload is not an MP4 container")
        return await self._authorized_upload(
            f"/integrations/telegram/video/content-drafts/{canonical_id}/media",
            telegram_user_id,
            content,
            filename="openmontage-output.mp4",
            media_type="video/mp4",
            idempotency_key=idempotency_key,
        )

    async def cancel_video_render(
        self, telegram_user_id: int, render_id: str
    ) -> dict[str, object]:
        """Request cancellation of one owner-scoped local render through video:cancel."""
        canonical_id = str(UUID(render_id))
        return await self._authorized(
            "DELETE",
            f"/integrations/telegram/video/renders/{canonical_id}",
            telegram_user_id,
        )

    async def submit_video_scene_job(
        self,
        telegram_user_id: int,
        asset_id: str,
        *,
        threshold: float = 0.30,
        max_scene_changes: int = 24,
        idempotency_key: str,
    ) -> dict[str, object]:
        """Queue bounded owner-scoped scene analysis through the explicit video:analyze scope."""
        canonical_id = str(UUID(asset_id))
        if isinstance(threshold, bool) or not isinstance(threshold, (int, float)) or not 0.05 <= threshold <= 0.95:
            raise ValueError("Scene threshold must be between 0.05 and 0.95")
        if isinstance(max_scene_changes, bool) or not isinstance(max_scene_changes, int) or not 1 <= max_scene_changes <= 24:
            raise ValueError("Maximum scene changes must be between 1 and 24")
        if (
            not isinstance(idempotency_key, str)
            or not idempotency_key.strip()
            or len(idempotency_key) > 255
            or any(ord(char) in {10, 13} for char in idempotency_key)
        ):
            raise ValueError("Scene-job idempotency key must contain 1 to 255 safe characters")
        return await self._authorized(
            "POST",
            "/integrations/telegram/video/scene-jobs",
            telegram_user_id,
            {
                "asset_id": canonical_id,
                "threshold": float(threshold),
                "max_scene_changes": max_scene_changes,
            },
            idempotency_key=idempotency_key.strip(),
        )

    async def list_video_scene_jobs(
        self,
        telegram_user_id: int,
        *,
        limit: int = 10,
        cursor: str | None = None,
    ) -> dict[str, object]:
        """List one bounded owner-scoped page of scene-analysis jobs."""
        if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 20:
            raise ValueError("Video scene page limit must be between 1 and 20")
        params: dict[str, str | int] = {"limit": limit}
        if cursor is not None:
            if (
                not isinstance(cursor, str)
                or not cursor
                or len(cursor) > 512
                or not cursor.isascii()
                or not cursor.replace("_", "").replace("-", "").isalnum()
            ):
                raise ValueError("Invalid video scene page cursor")
            params["cursor"] = cursor
        return await self._authorized(
            "GET",
            f"/integrations/telegram/video/scene-jobs?{urlencode(params)}",
            telegram_user_id,
        )

    async def get_video_scene_job(
        self, telegram_user_id: int, job_id: str
    ) -> dict[str, object]:
        """Read one owner-scoped scene-analysis job through video:read."""
        canonical_id = str(UUID(job_id))
        return await self._authorized(
            "GET",
            f"/integrations/telegram/video/scene-jobs/{canonical_id}",
            telegram_user_id,
        )

    async def cancel_video_scene_job(
        self, telegram_user_id: int, job_id: str
    ) -> dict[str, object]:
        """Cancel one owner-scoped scene-analysis job through video:cancel."""
        canonical_id = str(UUID(job_id))
        return await self._authorized(
            "POST",
            f"/integrations/telegram/video/scene-jobs/{canonical_id}/cancel",
            telegram_user_id,
        )

    async def create_todo(
        self,
        telegram_user_id: int,
        *,
        title: str,
        idempotency_key: str,
        priority: str = "normal",
        deadline_at: str | None = None,
    ) -> dict[str, object]:
        """Create one private personal Todo in Hub with update-level idempotency."""
        if not isinstance(title, str) or not 1 <= len(title.strip()) <= 500:
            raise ValueError("Todo title must contain 1 to 500 characters")
        if not isinstance(priority, str) or priority not in {"low", "normal", "high", "urgent"}:
            raise ValueError("Todo priority is invalid")
        if (
            not isinstance(idempotency_key, str)
            or not re.fullmatch(r"[A-Za-z0-9._:-]{8,255}", idempotency_key)
        ):
            raise ValueError("Todo idempotency key is invalid")
        payload: dict[str, object] = {
            "title": title.strip(),
            "priority": priority,
        }
        if deadline_at is not None:
            if not isinstance(deadline_at, str) or len(deadline_at) > 64:
                raise ValueError("Todo deadline must be a timezone-aware ISO-8601 value")
            try:
                parsed_deadline = datetime.fromisoformat(deadline_at.replace("Z", "+00:00"))
            except ValueError:
                raise ValueError("Todo deadline must be a timezone-aware ISO-8601 value") from None
            if parsed_deadline.tzinfo is None or parsed_deadline.utcoffset() is None:
                raise ValueError("Todo deadline must include a timezone")
            payload["deadline_at"] = parsed_deadline.isoformat()
        return await self._authorized(
            "POST",
            "/integrations/telegram/todos",
            telegram_user_id,
            payload,
            idempotency_key=idempotency_key,
        )

    async def list_todos(
        self,
        telegram_user_id: int,
        *,
        limit: int = 20,
        status: str | None = "queued",
    ) -> dict[str, object]:
        """List the exact paired client's personal Todo records."""
        if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 50:
            raise ValueError("Todo list limit must be between 1 and 50")
        allowed_statuses = {"queued", "running", "waiting_approval", "succeeded", "failed", "cancelled", "rejected"}
        params: dict[str, str | int] = {"limit": limit}
        if status is not None:
            if not isinstance(status, str) or status not in allowed_statuses:
                raise ValueError("Todo status filter is invalid")
            params["status"] = status
        return await self._authorized(
            "GET",
            "/integrations/telegram/todos?" + urlencode(params),
            telegram_user_id,
        )

    async def complete_todo(
        self,
        telegram_user_id: int,
        todo_id: str,
    ) -> dict[str, object]:
        """Mark one open owner-private Todo completed."""
        canonical_id = str(UUID(todo_id))
        return await self._authorized(
            "POST",
            f"/integrations/telegram/todos/{canonical_id}/complete",
            telegram_user_id,
            {},
        )

    async def cancel_todo(
        self,
        telegram_user_id: int,
        todo_id: str,
    ) -> dict[str, object]:
        """Cancel one open owner-private Todo."""
        canonical_id = str(UUID(todo_id))
        return await self._authorized(
            "POST",
            f"/integrations/telegram/todos/{canonical_id}/cancel",
            telegram_user_id,
            {},
        )

    async def create_memory(
        self,
        telegram_user_id: int,
        *,
        category: str,
        content: str,
        idempotency_key: str,
        memory_type: str = "unspecified",
        memory_stage: str = "retained",
        provenance: str = "telegram-owner-authored",
        confidence: float = 0.7,
    ) -> dict[str, object]:
        """Create one owner-private note through HUB with update-level idempotency."""
        if not isinstance(category, str) or not 1 <= len(category.strip()) <= 80:
            raise ValueError("Memory category must contain 1 to 80 characters")
        if not isinstance(content, str) or not 1 <= len(content.strip()) <= 2000:
            raise ValueError("Memory content must contain 1 to 2000 characters")
        if (
            not isinstance(idempotency_key, str)
            or not re.fullmatch(r"[A-Za-z0-9._:-]{1,128}", idempotency_key)
        ):
            raise ValueError("Memory idempotency key is invalid")
        if memory_type not in {"unspecified", "episodic", "semantic", "procedural"}:
            raise ValueError("Memory type is invalid")
        if memory_stage not in {"working", "lesson_candidate", "retained"}:
            raise ValueError("Memory lifecycle stage is invalid")
        if (
            isinstance(confidence, bool)
            or not isinstance(confidence, (int, float))
            or not math.isfinite(float(confidence))
            or not 0.0 <= float(confidence) <= 1.0
        ):
            raise ValueError("Memory confidence must be between 0 and 1")
        return await self._authorized(
            "POST",
            "/integrations/telegram/memory",
            telegram_user_id,
            {
                "memory_type": memory_type,
                "memory_stage": memory_stage,
                "category": category.strip(),
                "content": content.strip(),
                "provenance": provenance,
                "confidence": float(confidence),
            },
            idempotency_key=idempotency_key,
        )

    async def list_memory(
        self,
        telegram_user_id: int,
        *,
        limit: int = 20,
    ) -> dict[str, object]:
        """List bounded private memory entries through the paired HUB route."""
        if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 50:
            raise ValueError("Memory list limit must be between 1 and 50")
        path = "/integrations/telegram/memory?" + urlencode({"limit": limit})
        return await self._authorized("GET", path, telegram_user_id)

    async def search_memory(self, telegram_user_id: int, query: str) -> dict[str, object]:
        return await self._authorized(
            "POST",
            "/integrations/telegram/memory/search",
            telegram_user_id,
            {"query": query, "limit": 5},
        )

    async def assemble_context(
        self,
        telegram_user_id: int,
        query: str,
        *,
        include_memory: bool = True,
        include_knowledge: bool = True,
        knowledge_freshness_policy: str = "include_all",
        memory_types: list[str] | None = None,
    ) -> dict[str, object]:
        """Retrieve bounded owner-private memory and knowledge evidence through HUB."""
        if not isinstance(query, str) or not 1 <= len(query.strip()) <= 200:
            raise ValueError("Context query must contain 1 to 200 characters")
        if type(include_memory) is not bool or type(include_knowledge) is not bool:
            raise ValueError("Context inclusion flags must be booleans")
        if (
            not isinstance(knowledge_freshness_policy, str)
            or knowledge_freshness_policy not in {"include_all", "owner_reviewed_current_only"}
        ):
            raise ValueError("Knowledge freshness policy is invalid")
        allowed_types = {"unspecified", "episodic", "semantic", "procedural"}
        if memory_types is not None and (
            type(memory_types) is not list
            or len(memory_types) > 4
            or any(not isinstance(item, str) or item not in allowed_types for item in memory_types)
            or len(set(memory_types)) != len(memory_types)
        ):
            raise ValueError("Memory type filters are invalid")
        return await self._authorized(
            "POST",
            "/integrations/telegram/context/assemble",
            telegram_user_id,
            {
                "query": query.strip(),
                "include_memory": include_memory,
                "include_knowledge": include_knowledge,
                "knowledge_freshness_policy": knowledge_freshness_policy,
                "memory_types": memory_types,
            },
        )

    async def get_memory_entry(
        self, telegram_user_id: int, memory_id: str
    ) -> dict[str, object]:
        """Inspect one owner-owned memory entry through memory:search."""
        canonical_id = str(UUID(memory_id))
        return await self._authorized(
            "GET",
            f"/integrations/telegram/memory/{canonical_id}",
            telegram_user_id,
        )

    async def approve_memory_entry(
        self, telegram_user_id: int, memory_id: str
    ) -> dict[str, object]:
        """Approve one explicitly selected memory entry through memory:write."""
        canonical_id = str(UUID(memory_id))
        return await self._authorized(
            "POST",
            f"/integrations/telegram/memory/{canonical_id}/approve",
            telegram_user_id,
            {},
        )

    async def preview_memory_dream(
        self, telegram_user_id: int, *, limit: int = 100, similarity_threshold: float = 0.82
    ) -> dict[str, object]:
        """Request a read-only owner-scoped memory consolidation preview."""
        if not 1 <= limit <= 100:
            raise ValueError("Memory review limit must be between 1 and 100")
        if not 0.75 <= similarity_threshold <= 1.0:
            raise ValueError("Memory similarity threshold must be between 0.75 and 1.0")
        return await self._authorized(
            "POST",
            "/integrations/telegram/memory/dream/preview",
            telegram_user_id,
            {"limit": limit, "similarity_threshold": similarity_threshold},
        )

    async def preview_memory_validation(
        self, telegram_user_id: int, *, limit: int = 100, similarity_threshold: float = 0.72
    ) -> dict[str, object]:
        """Request read-only owner-scoped memory validation hints."""
        if not 1 <= limit <= 100:
            raise ValueError("Memory validation limit must be between 1 and 100")
        if not 0.65 <= similarity_threshold <= 1.0:
            raise ValueError("Memory validation threshold must be between 0.65 and 1.0")
        return await self._authorized(
            "POST",
            "/integrations/telegram/memory/validate/preview",
            telegram_user_id,
            {"limit": limit, "similarity_threshold": similarity_threshold},
        )

    async def analyze_goal(
        self, telegram_user_id: int, goal: str
    ) -> dict[str, object]:
        """Run HUB's deterministic read-only goal preflight for one bounded goal."""
        if not isinstance(goal, str) or not goal.strip() or len(goal) > 1_000:
            raise ValueError("Goal analysis input must contain 1 to 1000 characters")
        return await self._authorized(
            "POST",
            "/integrations/telegram/agent/work-orders/analyze",
            telegram_user_id,
            {"goal": goal.strip()},
        )

    async def preview_agent_plan(
        self,
        telegram_user_id: int,
        goal: str,
        *,
        provider_mode: str = "local",
    ) -> dict[str, object]:
        """Request a non-executing, bounded plan preview from the owner-scoped Hub."""
        if not isinstance(goal, str) or not goal.strip() or len(goal) > 1_000:
            raise ValueError("Agent planning goal must contain 1 to 1000 characters")
        if provider_mode not in {"local", "remote"}:
            raise ValueError("Agent planning provider mode must be local or remote")
        return await self._authorized(
            "POST",
            "/integrations/telegram/agent/plan-preview",
            telegram_user_id,
            {"goal": goal.strip(), "provider_mode": provider_mode},
        )

    async def create_persisted_agent_plan(
        self,
        telegram_user_id: int,
        goal: str,
        *,
        provider_mode: str = "local",
        expires_in_seconds: int = 900,
    ) -> dict[str, object]:
        """Create an encrypted, owner/client-bound HUB WorkOrder plan without executing it."""
        if not isinstance(goal, str) or not goal.strip() or len(goal) > 1_000:
            raise ValueError("Agent planning goal must contain 1 to 1000 characters")
        if provider_mode not in {"local", "remote"}:
            raise ValueError("Agent planning provider mode must be local or remote")
        if (
            isinstance(expires_in_seconds, bool)
            or not isinstance(expires_in_seconds, int)
            or not 60 <= expires_in_seconds <= 86_400
        ):
            raise ValueError("Persisted plan lifetime must be between 60 and 86400 seconds")
        result = await self._authorized(
            "POST",
            "/integrations/telegram/agent/plans",
            telegram_user_id,
            {
                "goal": goal.strip(),
                "provider_mode": provider_mode,
                "expires_in_seconds": expires_in_seconds,
            },
        )
        plan_id = _canonical_request_id(result.get("hub_plan_id"))
        digest = result.get("hub_plan_digest")
        if (
            result.get("contract_version") != "telegram_persisted_agent_plan.v1"
            or plan_id is None
            or not isinstance(digest, str)
            or not re.fullmatch(r"[0-9a-f]{64}", digest)
            or result.get("provider_mode") != provider_mode
            or result.get("execution_started") is not False
            or type(result.get("tasks_created")) is not int
            or result.get("tasks_created") != 0
            or not isinstance(result.get("plan_contract"), dict)
            or result["plan_contract"].get("contract_version") != "telegram_agent_plan.v1"
        ):
            raise HubClientError("Hub returned an invalid persisted agent-plan contract")
        for revision_name in ("work_order_revision", "plan_revision"):
            revision = result.get(revision_name)
            if type(revision) is not int or revision < 1:
                raise HubClientError("Hub returned invalid persisted plan revision metadata")
        if not isinstance(result.get("work_order_digest"), str) or not re.fullmatch(
            r"[0-9a-f]{64}", result["work_order_digest"]
        ):
            raise HubClientError("Hub returned an invalid WorkOrder digest")
        return result

    async def bind_agent_plan_task(
        self,
        telegram_user_id: int,
        *,
        hub_plan_id: str,
        el_ai_plan_id: str,
        step_id: str,
        task_id: str,
    ) -> dict[str, object]:
        """Persist an idempotent binding; all step semantics are derived by HUB."""
        normalized_hub_plan = _canonical_request_id(hub_plan_id)
        normalized_local_plan = _canonical_request_id(el_ai_plan_id)
        normalized_task = _canonical_request_id(task_id)
        if (
            normalized_hub_plan is None
            or normalized_local_plan is None
            or normalized_task is None
            or not isinstance(step_id, str)
            or not re.fullmatch(r"[a-z][a-z0-9_-]{0,39}", step_id)
        ):
            raise ValueError("Task-plan binding identifiers are invalid")
        result = await self._authorized(
            "POST",
            f"/integrations/telegram/agent/plans/{normalized_hub_plan}/bindings",
            telegram_user_id,
            {
                "el_ai_plan_id": normalized_local_plan,
                "step_id": step_id,
                "task_id": normalized_task,
            },
        )
        if (
            result.get("contract_version") != "telegram_task_plan_binding.v1"
            or result.get("hub_plan_id") != normalized_hub_plan
            or result.get("el_ai_plan_id") != normalized_local_plan
            or result.get("step_id") != step_id
            or result.get("task_id") != normalized_task
            or _canonical_request_id(result.get("binding_id")) is None
            or not isinstance(result.get("step_digest"), str)
            or not re.fullmatch(r"[0-9a-f]{64}", result["step_digest"])
            or not isinstance(result.get("created"), bool)
        ):
            raise HubClientError("Hub returned a mismatched task-plan binding")
        return result

    async def list_agent_plan_bindings(
        self,
        telegram_user_id: int,
        *,
        hub_plan_id: str,
        el_ai_plan_id: str,
    ) -> dict[str, object]:
        """Read bounded binding metadata for one exact HUB/EL_AI plan pair."""
        normalized_hub_plan = _canonical_request_id(hub_plan_id)
        normalized_local_plan = _canonical_request_id(el_ai_plan_id)
        if normalized_hub_plan is None or normalized_local_plan is None:
            raise ValueError("Task-plan identifiers are invalid")
        path = (
            f"/integrations/telegram/agent/plans/{normalized_hub_plan}/bindings?"
            + urlencode({"el_ai_plan_id": normalized_local_plan})
        )
        result = await self._authorized("GET", path, telegram_user_id)
        bindings = result.get("bindings")
        if (
            result.get("contract_version") != "telegram_task_plan_bindings.v1"
            or result.get("hub_plan_id") != normalized_hub_plan
            or result.get("el_ai_plan_id") != normalized_local_plan
            or not isinstance(result.get("hub_plan_digest"), str)
            or not re.fullmatch(r"[0-9a-f]{64}", result["hub_plan_digest"])
            or not isinstance(bindings, list)
            or len(bindings) > 8
            or result.get("count") != len(bindings)
            or result.get("execution_authorized") is not False
            or result.get("goal_satisfaction") != "not_evaluated"
        ):
            raise HubClientError("Hub returned an invalid task-plan binding reconciliation response")
        seen_steps: set[str] = set()
        seen_tasks: set[str] = set()
        for binding in bindings:
            if not isinstance(binding, dict):
                raise HubClientError("Hub returned an invalid task-plan binding item")
            step = binding.get("step_id")
            task = _canonical_request_id(binding.get("task_id"))
            capabilities = binding.get("required_capabilities")
            criteria = binding.get("verifies_criteria")
            if (
                not isinstance(step, str)
                or not re.fullmatch(r"[a-z][a-z0-9_-]{0,39}", step)
                or task is None
                or step in seen_steps
                or task in seen_tasks
                or not isinstance(capabilities, list)
                or len(capabilities) > 12
                or any(
                    not isinstance(item, str)
                    or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.:-]{0,119}", item)
                    for item in capabilities
                )
                or capabilities != sorted(set(capabilities))
                or not isinstance(criteria, list)
                or not 1 <= len(criteria) <= 12
                or any(
                    not isinstance(item, str)
                    or not re.fullmatch(r"ac_[0-9]{3}", item)
                    for item in criteria
                )
                or criteria != sorted(set(criteria))
                or not isinstance(binding.get("step_digest"), str)
                or not re.fullmatch(r"[0-9a-f]{64}", binding["step_digest"])
                or not isinstance(binding.get("task_description_digest"), str)
                or not re.fullmatch(r"[0-9a-f]{64}", binding["task_description_digest"])
            ):
                raise HubClientError("Hub returned duplicate or malformed task-plan bindings")
            seen_steps.add(step)
            seen_tasks.add(task)
        return result


    async def get_agent_plan_execution_evidence(
        self,
        telegram_user_id: int,
        *,
        hub_plan_id: str,
        el_ai_plan_id: str,
    ) -> dict[str, object]:
        """Read server-verified, digest-only execution evidence for one exact plan pair."""
        normalized_hub_plan = _canonical_request_id(hub_plan_id)
        normalized_local_plan = _canonical_request_id(el_ai_plan_id)
        if normalized_hub_plan is None or normalized_local_plan is None:
            raise ValueError("Task-plan identifiers are invalid")
        path = (
            f"/integrations/telegram/agent/plans/{normalized_hub_plan}/evidence?"
            + urlencode({"el_ai_plan_id": normalized_local_plan})
        )
        result = await self._authorized("GET", path, telegram_user_id)
        steps = result.get("steps")
        if (
            result.get("contract_version") != "telegram_task_execution_evidence.v1"
            or result.get("hub_plan_id") != normalized_hub_plan
            or result.get("el_ai_plan_id") != normalized_local_plan
            or not isinstance(result.get("hub_plan_digest"), str)
            or not re.fullmatch(r"[0-9a-f]{64}", result["hub_plan_digest"])
            or not isinstance(steps, list)
            or not 1 <= len(steps) <= 8
            or result.get("count") != len(steps)
            or result.get("goal_satisfaction") != "not_evaluated"
            or result.get("read_only") is not True
            or result.get("execution_started") is not False
            or result.get("permissions_changed") is not False
        ):
            raise HubClientError("Hub returned an invalid Telegram execution-evidence response")
        seen_steps: set[str] = set()
        seen_tasks: set[str] = set()
        allowed_binding_states = {"verified", "unknown", "conflicting"}
        allowed_execution_states = {
            "succeeded", "failed", "unknown", "not_observed", "not_trusted"
        }
        allowed_task_states = {
            "queued", "running", "waiting_approval", "succeeded",
            "failed", "cancelled", "rejected", "not_submitted",
        }
        for item in steps:
            if not isinstance(item, dict):
                raise HubClientError("Hub returned an invalid Telegram execution-evidence step")
            step_id = item.get("step_id")
            state = item.get("binding_status")
            execution_state = item.get("execution_status")
            task_id = item.get("task_id")
            if (
                not isinstance(step_id, str)
                or not re.fullmatch(r"[a-z][a-z0-9_-]{0,39}", step_id)
                or step_id in seen_steps
                or not isinstance(state, str)
                or state not in allowed_binding_states
                or not isinstance(execution_state, str)
                or execution_state not in allowed_execution_states
            ):
                raise HubClientError("Hub returned duplicate or malformed execution-evidence steps")
            seen_steps.add(step_id)
            if task_id is not None:
                normalized_task = _canonical_request_id(task_id)
                if normalized_task is None or normalized_task in seen_tasks:
                    raise HubClientError("Hub returned an invalid execution-evidence task identity")
                seen_tasks.add(normalized_task)
            task_status = item.get("task_status")
            if task_status is not None and (
                not isinstance(task_status, str)
                or task_status not in allowed_task_states
            ):
                raise HubClientError("Hub returned an invalid execution-evidence task status")
            attempts = item.get("attempt_count")
            if attempts is not None and (
                isinstance(attempts, bool)
                or not isinstance(attempts, int)
                or not 1 <= attempts <= 100
            ):
                raise HubClientError("Hub returned an invalid execution-evidence attempt count")
            description_digest = item.get("task_description_digest")
            if description_digest is not None and (
                not isinstance(description_digest, str)
                or not re.fullmatch(r"[0-9a-f]{64}", description_digest)
            ):
                raise HubClientError("Hub returned an invalid task-description digest")
            result_digest = item.get("result_digest")
            if result_digest is not None and (
                not isinstance(result_digest, str)
                or not re.fullmatch(r"[0-9a-f]{64}", result_digest)
            ):
                raise HubClientError("Hub returned an invalid worker-result digest")
            if execution_state in {"succeeded", "failed"} and (
                state != "verified" or result_digest is None or attempts is None
                or task_status not in {"succeeded", "failed", "cancelled", "rejected"}
            ):
                raise HubClientError("Hub returned incomplete terminal execution evidence")
            criteria = item.get("verifies_criteria")
            if criteria is not None and (
                not isinstance(criteria, list)
                or len(criteria) > 12
                or any(
                    not isinstance(value, str)
                    or not re.fullmatch(r"ac_[0-9]{3}", value)
                    for value in criteria
                )
                or criteria != sorted(set(criteria))
            ):
                raise HubClientError("Hub returned invalid execution-evidence criterion metadata")
        return result


    async def create_task(
        self, telegram_user_id: int, task_type: str, description: str, idempotency_key: str
    ) -> dict[str, object]:
        return await self._authorized(
            "POST",
            "/integrations/telegram/tasks",
            telegram_user_id,
            {"task_type": task_type, "description": description},
            idempotency_key=idempotency_key,
        )

    async def close(self) -> None:
        await self._client.aclose()
