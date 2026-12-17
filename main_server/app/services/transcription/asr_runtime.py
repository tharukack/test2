import asyncio
import time
from dataclasses import dataclass, field
from typing import Dict, Optional, Tuple

@dataclass
class UtteranceState:
    created_ts: float = field(default_factory=time.time)
    last_seen_ts: float = field(default_factory=time.time)

    # chunk_index -> text
    chunks: Dict[int, str] = field(default_factory=dict)

    # final chunk index (known from client header)
    final_index: Optional[int] = None

    # completed when final chunk arrives
    done: asyncio.Future = field(default_factory=asyncio.Future)

    def merge_text(self) -> str:
        if self.final_index is None:
            # merge whatever we have
            ordered = [self.chunks[k] for k in sorted(self.chunks.keys())]
            return " ".join([t for t in ordered if t]).strip()

        ordered = [self.chunks.get(i, "") for i in range(self.final_index + 1)]
        return " ".join([t for t in ordered if t]).strip()


class UtteranceRegistry:
    """
    Keeps in-memory state for active utterances.
    Key: (session_id, utterance_id)
    """
    def __init__(self, ttl_s: int = 600):
        self.ttl_s = ttl_s
        self._lock = asyncio.Lock()
        self._items: Dict[Tuple[str, str], UtteranceState] = {}

    async def get_or_create(self, session_id: str, utterance_id: str) -> UtteranceState:
        async with self._lock:
            key = (session_id, utterance_id)
            st = self._items.get(key)
            if st is None:
                st = UtteranceState()
                self._items[key] = st
            return st

    async def set_final_index(self, session_id: str, utterance_id: str, final_index: int):
        st = await self.get_or_create(session_id, utterance_id)
        st.final_index = final_index

    async def update_chunk(self, session_id: str, utterance_id: str, chunk_index: int, text: str):
        st = await self.get_or_create(session_id, utterance_id)
        st.last_seen_ts = time.time()
        st.chunks[int(chunk_index)] = (text or "").strip()

    async def mark_done_if_final(self, session_id: str, utterance_id: str, chunk_index: int, is_final: bool):
        st = await self.get_or_create(session_id, utterance_id)
        st.last_seen_ts = time.time()

        # Only complete if:
        # - message says final
        # - and it is the expected final_index (if known)
        if is_final:
            if st.final_index is None or int(chunk_index) == int(st.final_index):
                if not st.done.done():
                    st.done.set_result(st.merge_text())

    async def await_final(self, session_id: str, utterance_id: str, timeout_s: float) -> str:
        st = await self.get_or_create(session_id, utterance_id)
        return await asyncio.wait_for(st.done, timeout=timeout_s)

    async def discard(self, session_id: str, utterance_id: str) -> None:
        async with self._lock:
            state = self._items.pop((session_id, utterance_id), None)
            if state is not None and not state.done.done():
                state.done.cancel()

    async def cleanup_loop(self):
        """Optional: run in background to cleanup stale utterances."""
        while True:
            await asyncio.sleep(5)
            now = time.time()
            async with self._lock:
                dead = []
                for key, st in self._items.items():
                    if now - st.last_seen_ts > self.ttl_s:
                        dead.append(key)
                for key in dead:
                    st = self._items.pop(key, None)
                    if st and not st.done.done():
                        st.done.cancel()