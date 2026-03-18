import asyncio
import logging
import redis.asyncio as redis

logger = logging.getLogger(__name__)


class AsrOutListener:
    """
    Continuously reads ASR output stream and updates registry.
    """
    def __init__(self, r: redis.Redis, out_stream: str, registry, block_ms: int = 2000):
        self.r = r
        self.out_stream = out_stream
        self.registry = registry
        self.block_ms = block_ms
        self._task: asyncio.Task | None = None
        self._stop = asyncio.Event()

        # last_id: start from "$" to ignore old entries on boot
        self.last_id = "$"

    async def start(self):
        if self._task is None:
            self._task = asyncio.create_task(self._run())

    async def stop(self):
        self._stop.set()
        if self._task:
            self._task.cancel()

    async def _run(self):
        while not self._stop.is_set():
            try:
                resp = await self.r.xread(
                    {self.out_stream: self.last_id},
                    count=200,
                    block=self.block_ms
                )
            except redis.RedisError as exc:
                logger.warning(
                    "ASR output listener lost Redis connection. Retrying in 5 seconds. error=%s",
                    exc,
                )
                await asyncio.sleep(5)
                continue

            if not resp:
                continue

            for _, entries in resp:
                for entry_id, data in entries:
                    self.last_id = entry_id

                    # expected fields from ASR worker output stream:
                    # session_id, utterance_id, chunk_index, is_final, text
                    s = data.get("session_id")
                    u = data.get("utterance_id")
                    cidx = data.get("chunk_index")
                    txt = data.get("text", "")
                    is_final = str(data.get("is_final", "0")) == "1"

                    if not (s and u and cidx is not None):
                        continue

                    try:
                        ci = int(cidx)
                    except Exception:
                        continue

                    await self.registry.update_chunk(s, u, ci, txt)
                    await self.registry.mark_done_if_final(s, u, ci, is_final)
