from __future__ import annotations

import asyncio
import contextlib
import logging

from app.models import CycleTrigger
from app.services.cycle_runner import CycleAlreadyRunningError, CycleRunner

logger = logging.getLogger(__name__)


class CycleScheduler:
    """Asyncio background scheduler triggering periodic brand-updating cycles."""

    def __init__(
        self,
        cycle_runner: CycleRunner,
        *,
        interval_minutes: int = 15,
        enabled: bool = True,
    ) -> None:
        self.cycle_runner = cycle_runner
        self.interval_seconds = max(1, interval_minutes) * 60
        self.enabled = enabled
        self._stop_event = asyncio.Event()
        self._task: asyncio.Task[None] | None = None

    async def start(self) -> None:
        """Start the periodic background loop if enabled."""
        if not self.enabled or self._task is not None:
            return
        self._stop_event.clear()
        self._task = asyncio.create_task(self._run_loop(), name="brand-cycle-scheduler")

    async def stop(self) -> None:
        """Stop the periodic background loop gracefully."""
        if self._task is None:
            return
        self._stop_event.set()
        self._task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await self._task
        self._task = None

    async def _run_loop(self) -> None:
        while not self._stop_event.is_set():
            try:
                await asyncio.wait_for(
                    self._stop_event.wait(), timeout=float(self.interval_seconds)
                )
                break
            except TimeoutError:
                pass

            try:
                await self.cycle_runner.run_cycle(trigger=CycleTrigger.SCHEDULED)
            except CycleAlreadyRunningError:
                logger.info("Scheduled cycle skipped because a cycle is already running.")
            except Exception as exc:
                logger.exception("Scheduled cycle failed: %s", exc)
