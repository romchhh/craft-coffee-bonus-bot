"""Quest lifecycle + delayed receipt reconciliation."""
from __future__ import annotations

import asyncio
import logging

log = logging.getLogger(__name__)

_task: asyncio.Task | None = None
_stop: asyncio.Event | None = None


async def _loop() -> None:
    assert _stop is not None
    while not _stop.is_set():
        try:
            from services.quest_admin import tick_lifecycle

            await asyncio.to_thread(tick_lifecycle)
        except Exception:
            log.exception("quest lifecycle tick")
        try:
            await asyncio.wait_for(_stop.wait(), timeout=60)
        except asyncio.TimeoutError:
            continue


def start_quest_cron() -> None:
    global _task, _stop
    if _task and not _task.done():
        return
    _stop = asyncio.Event()
    _task = asyncio.create_task(_loop(), name="quest_cron")
    log.info("quest cron started")


async def stop_quest_cron() -> None:
    global _task, _stop
    if _stop:
        _stop.set()
    if _task:
        _task.cancel()
        try:
            await _task
        except asyncio.CancelledError:
            pass
        _task = None
        _stop = None
