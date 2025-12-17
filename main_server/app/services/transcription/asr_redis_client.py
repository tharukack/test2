import time
import base64

class AsrRedisClient:
    def __init__(self, redis_client, in_stream: str):
        self.r = redis_client
        self.in_stream = in_stream

    async def push_chunk(
        self,
        session_id: str,
        utterance_id: str,
        chunk_index: int,
        is_final: bool,
        audio_bytes_wav_or_pcm: bytes,
        audio_format: str = "pcm16"
    ) -> str:
        audio_b64 = base64.b64encode(audio_bytes_wav_or_pcm).decode("utf-8")

        msg = {
            "session_id": session_id,
            "utterance_id": utterance_id,
            "chunk_index": str(chunk_index),
            "is_final": "1" if is_final else "0",
            "audio_b64": audio_b64,
            "ts": str(int(time.time())),
            "audio_format": audio_format,
        }

        msg_id = await self.r.xadd(self.in_stream, msg)
        return msg_id