"""Streaming client for the private local TTS worker."""

import asyncio
import struct
from time import monotonic
from uuid import uuid4

import httpx


RECORD = struct.Struct("!cI")


class SynthesisError(RuntimeError):
    pass


class PocketClient:
    def __init__(self, http: httpx.AsyncClient):
        self.http = http

    async def synthesize(self, text, play):
        path = "/synthesis/" + uuid4().hex
        finished = False
        try:
            # The warmed CPU model handles one phrase at a time. Bound contention across sessions.
            deadline = monotonic() + 4
            while True:
                async with self.http.stream("POST", path, json={"text": text}) as response:
                    if response.status_code != 409:
                        response.raise_for_status()
                        await self.read_audio(response, play)
                        finished = True
                        return
                if monotonic() >= deadline:
                    raise SynthesisError("Local TTS worker is busy")
                await asyncio.sleep(0.08)
        finally:
            if not finished:
                try:
                    await self.http.delete(path, timeout=1)
                except httpx.HTTPError:
                    pass

    async def read_audio(self, response, play):
        pending = bytearray()
        played = False
        async for chunk in response.aiter_bytes():
            pending.extend(chunk)
            while len(pending) >= RECORD.size:
                kind, size = RECORD.unpack_from(pending)
                if size > 16_384:
                    raise SynthesisError("Invalid local TTS frame")
                end = RECORD.size + size
                if len(pending) < end:
                    break
                payload = bytes(pending[RECORD.size:end])
                del pending[:end]
                if kind == b"D" and played:
                    return
                if kind != b"A" or not 0 < size <= 3840 or size % 2:
                    raise SynthesisError("Local TTS did not return valid audio")
                played = True
                await play(payload)
        raise SynthesisError("Local TTS worker stopped before completing the phrase")
