import asyncio
from dataclasses import dataclass
from typing import Dict, Callable, Awaitable
import logging


logger = logging.getLogger(__name__)

@dataclass
class InFlightQuery:
    query: str
    task: asyncio.Task

class QueryManager:
    def __init__(self):
        self._inflight: Dict[str, InFlightQuery] = {}
        self._lock = asyncio.Lock()

    def _normalise(self, text: str) -> str:
        # basic normalisation so small ASR changes don't break prefix checks
        return " ".join(text.strip().lower().split())

    def _is_same_utterance(self, old_q: str, new_q: str) -> bool:
        """
        Returns True if new_q looks like a continuation / re-speak of old_q.

        We normalise and then treat "same prefix either way" as same utterance.
        - new starts with old (user added more)
        - old starts with new (user cut off / re-said)
        """
        old_n = self._normalise(old_q)
        new_n = self._normalise(new_q)

        if not old_n or not new_n:
            return False

        return (
            new_n.startswith(old_n) or  # "hey show my heart now" vs "hey show my heart"
            old_n.startswith(new_n)     # "hey show my heart" vs "hey show my heart please"
        )

    async def submit(
        self,
        device_id: str,
        query_text: str,
        process_fn: Callable[[], Awaitable[None]],
    ):
        """
        - Cancels existing task for this device if it looks like the same utterance.
        - Starts a new process task and tracks it.
        """
        async with self._lock:
            current = self._inflight.get(device_id)

            if current is not None:
                if self._is_same_utterance(current.query, query_text):
                    # cancel old processing of essentially the same query
                    logger.warning("Previous task cancelled")
                    current.task.cancel()
                # whether we cancelled or not, we’re about to replace it
                # (if it's a completely different query, just override)
                else:
                    logger.warning(f"utterance not the same current: {current.query}  query: {query_text}")

            # create a new task
            task = asyncio.create_task(self._run_task(device_id, query_text, process_fn))
            self._inflight[device_id] = InFlightQuery(query=query_text, task=task)

    async def _run_task(
        self,
        device_id: str,
        query_text: str,
        process_fn: Callable[[], Awaitable[None]],
    ):
        try:
            await process_fn()
        except asyncio.CancelledError:
            # quietly drop cancelled work
            return
        finally:
            # cleanup only if we are still the current task
            async with self._lock:
                current = self._inflight.get(device_id)
                if current and current.task is asyncio.current_task():
                    del self._inflight[device_id]