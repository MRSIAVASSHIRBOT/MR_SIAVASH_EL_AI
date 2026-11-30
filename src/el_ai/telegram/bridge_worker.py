"""Bounded polling worker for the authenticated Cloudflare Telegram bridge."""

from __future__ import annotations

import asyncio
import json
import logging
import math
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime

from el_ai.integrations.request_context import request_correlation_scope
from el_ai.telegram.bridge import BridgeJob, TelegramBridgeClient, TelegramBridgeError

LOGGER = logging.getLogger("el_ai.telegram.bridge_worker")

JobHandler = Callable[[BridgeJob], Awaitable[str]]


def _valid_seconds(value: object, *, maximum: float) -> bool:
    """Accept only finite, positive numeric intervals within a hard ceiling."""
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and 0 < value <= maximum
        and math.isfinite(value)
    )


_STOPPED = object()

_MAX_TELEGRAM_REPLY_UNITS = 3900
_REPLY_TOO_LONG = (
    "پاسخ کامل این فرمان از ظرفیت یک پیام تلگرام بیشتر است. "
    "برای دریافت خروجی کامل از داشبورد Hub یا فرمان‌های صفحه‌بندی استفاده کن."
)
_REPLY_UNAVAILABLE = "فرمان پردازش شد، اما پاسخ متنی قابل‌ارسال دریافت نشد."


def _bound_telegram_reply(reply: object) -> str:
    """Return one safe Telegram-sized reply without silently truncating content."""
    if not isinstance(reply, str) or not reply.strip():
        return _REPLY_UNAVAILABLE
    try:
        utf16_units = len(reply.encode("utf-16-le")) // 2
    except UnicodeEncodeError:
        return _REPLY_UNAVAILABLE
    return reply if utf16_units <= _MAX_TELEGRAM_REPLY_UNITS else _REPLY_TOO_LONG


@dataclass(slots=True)
class BridgeWorkerMetrics:
    """Process-local aggregate metrics; never retain job or owner identifiers."""

    started_at: datetime = field(default_factory=lambda: datetime.now(UTC))
    polls: int = 0
    empty_polls: int = 0
    jobs_claimed: int = 0
    jobs_completed: int = 0
    handler_failures: int = 0
    transport_failures: int = 0
    shutdown_cancellations: int = 0
    last_successful_pull_at: datetime | None = None

    def record_pull(self, job_available: bool) -> None:
        self.polls += 1
        self.last_successful_pull_at = datetime.now(UTC)
        if job_available:
            self.jobs_claimed += 1
        else:
            self.empty_polls += 1

    def record_completion(self) -> None:
        self.jobs_completed += 1

    def record_handler_failure(self) -> None:
        self.handler_failures += 1

    def record_transport_failure(self) -> None:
        self.transport_failures += 1

    def record_shutdown_cancellation(self) -> None:
        self.shutdown_cancellations += 1

    def snapshot(self, *, now: datetime | None = None) -> dict[str, object]:
        current = now or datetime.now(UTC)
        last_pull_age = (
            max(0, int((current - self.last_successful_pull_at).total_seconds()))
            if self.last_successful_pull_at is not None
            else None
        )
        return {
            "event": "telegram_bridge_worker_metrics",
            "uptime_seconds": max(0, int((current - self.started_at).total_seconds())),
            "polls": self.polls,
            "empty_polls": self.empty_polls,
            "jobs_claimed": self.jobs_claimed,
            "jobs_completed": self.jobs_completed,
            "handler_failures": self.handler_failures,
            "transport_failures": self.transport_failures,
            "shutdown_cancellations": self.shutdown_cancellations,
            "last_successful_pull_age_seconds": last_pull_age,
        }

    def emit(self, logger: logging.Logger) -> dict[str, object]:
        """Emit aggregate operational state without request or identity data."""
        payload = self.snapshot()
        logger.info(
            "%s",
            json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")),
        )
        return payload


class TelegramBridgeWorker:
    """Poll leased jobs and complete them only after application handling succeeds.

    Failed handlers deliberately do not acknowledge a job. The edge lease expires
    and makes it eligible for a later attempt; no local unbounded retry queue is
    created and no job payload or reply is written to logs. Shutdown cancels an
    in-flight handler without acknowledging its lease, allowing safe redelivery.
    """

    def __init__(
        self,
        client: TelegramBridgeClient,
        handler: JobHandler,
        *,
        idle_seconds: float = 1.0,
        min_backoff_seconds: float = 1.0,
        max_backoff_seconds: float = 30.0,
        lease_renew_seconds: float = 20.0,
        metrics: BridgeWorkerMetrics | None = None,
    ) -> None:
        if not _valid_seconds(idle_seconds, maximum=60):
            raise ValueError("Bridge worker idle interval must be between 0 and 60 seconds")
        if (
            not _valid_seconds(min_backoff_seconds, maximum=60)
            or not _valid_seconds(max_backoff_seconds, maximum=300)
            or max_backoff_seconds < min_backoff_seconds
        ):
            raise ValueError("Bridge worker backoff bounds are invalid")
        if not _valid_seconds(lease_renew_seconds, maximum=45):
            raise ValueError("Bridge worker lease renewal interval must be between 0 and 45 seconds")
        self._client = client
        self._handler = handler
        self._idle_seconds = idle_seconds
        self._min_backoff = min_backoff_seconds
        self._max_backoff = max_backoff_seconds
        self._lease_renew_seconds = lease_renew_seconds
        self._metrics = metrics or BridgeWorkerMetrics()

    async def _wait_or_stop(self, stop: asyncio.Event, delay: float) -> None:
        try:
            await asyncio.wait_for(stop.wait(), timeout=delay)
        except TimeoutError:
            return

    async def _pull_or_stop(self, stop: asyncio.Event) -> BridgeJob | None | object:
        """Cancel a blocked bridge pull promptly when shutdown is requested."""
        pull_task = asyncio.create_task(self._client.pull())
        stop_task = asyncio.create_task(stop.wait())
        try:
            done, _pending = await asyncio.wait(
                (pull_task, stop_task),
                return_when=asyncio.FIRST_COMPLETED,
            )
            # If pull completed, return it; run() checks stop before handling a job.
            if pull_task in done:
                return await pull_task
            return _STOPPED
        finally:
            for task in (pull_task, stop_task):
                if not task.done():
                    task.cancel()
            await asyncio.gather(pull_task, stop_task, return_exceptions=True)

    async def _renew_until_handler_done(
        self,
        job: BridgeJob,
        handler_task: asyncio.Task[str],
    ) -> None:
        """Renew a lease before expiry while a bounded long-running handler is active."""
        while not handler_task.done():
            try:
                await asyncio.wait_for(
                    asyncio.shield(handler_task),
                    timeout=self._lease_renew_seconds,
                )
                return
            except TimeoutError:
                if handler_task.done():
                    return
                await self._client.renew(job)

    async def _handle_or_stop(self, stop: asyncio.Event, job: BridgeJob) -> str | object:
        """Cancel work on shutdown and renew its lease until processing finishes."""
        async def invoke_handler() -> str:
            # The Bridge job UUID is stable across lease retries. ContextVars flow
            # into HubClient calls made by this handler task and are reset on exit.
            with request_correlation_scope(job.job_id):
                return await self._handler(job)

        handler_task = asyncio.create_task(invoke_handler())
        stop_task = asyncio.create_task(stop.wait())
        heartbeat_task = asyncio.create_task(
            self._renew_until_handler_done(job, handler_task)
        )
        try:
            done, _pending = await asyncio.wait(
                (handler_task, stop_task, heartbeat_task),
                return_when=asyncio.FIRST_COMPLETED,
            )
            if handler_task in done:
                return await handler_task
            if stop_task in done:
                return _STOPPED
            if heartbeat_task in done:
                # A failed renewal means ownership may have expired. Cancel the
                # handler rather than risk uploading or acknowledging stale work.
                await heartbeat_task
                return await handler_task
            return _STOPPED
        finally:
            for task in (handler_task, stop_task, heartbeat_task):
                if not task.done():
                    task.cancel()
            await asyncio.gather(
                handler_task,
                stop_task,
                heartbeat_task,
                return_exceptions=True,
            )

    async def run(self, stop: asyncio.Event) -> None:
        """Run until stop is set; always emit aggregate metrics and close the client."""
        backoff = self._min_backoff
        try:
            while not stop.is_set():
                try:
                    job = await self._pull_or_stop(stop)
                    if job is _STOPPED:
                        break
                    self._metrics.record_pull(job is not None)
                    # A shutdown requested while pull was in flight must not start
                    # application work or acknowledge the lease.
                    if stop.is_set():
                        if job is not None:
                            self._metrics.record_shutdown_cancellation()
                        break
                    if job is None:
                        backoff = self._min_backoff
                        await self._wait_or_stop(stop, self._idle_seconds)
                        continue

                    try:
                        reply = await self._handle_or_stop(stop, job)
                    except asyncio.CancelledError:
                        raise
                    except Exception:  # noqa: BLE001 - do not leak exception text or kill worker
                        self._metrics.record_handler_failure()
                        LOGGER.error(
                            "Telegram bridge job handler failed; lease will expire and permit retry"
                        )
                        await self._wait_or_stop(stop, backoff)
                        backoff = min(backoff * 2, self._max_backoff)
                        continue

                    if reply is _STOPPED:
                        self._metrics.record_shutdown_cancellation()
                        break

                    # The edge sends one Telegram message per completion. Replace an
                    # oversized result with an explicit notice rather than allowing a
                    # client-side ValueError to terminate the consumer or truncating JSON.
                    reply = _bound_telegram_reply(reply)
                    # Keep completion outside the handler exception boundary:
                    # transport failures must use the same exponential backoff as pull.
                    await self._client.complete(job, reply)
                    self._metrics.record_completion()
                    backoff = self._min_backoff
                except asyncio.CancelledError:
                    raise
                except TelegramBridgeError as exc:
                    self._metrics.record_transport_failure()
                    LOGGER.warning(
                        "Telegram bridge transport failed; status=%s",
                        exc.status_code,
                    )
                    await self._wait_or_stop(stop, backoff)
                    backoff = min(backoff * 2, self._max_backoff)
        finally:
            try:
                self._metrics.emit(LOGGER)
            finally:
                await self._client.close()
