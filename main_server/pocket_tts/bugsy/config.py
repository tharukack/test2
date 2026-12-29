"""Runtime settings for the CPU speech synthesis worker."""
from dataclasses import dataclass
from os import environ


@dataclass(frozen=True)
class VoiceConfig:
    model: str
    threads: int
    conditioning: str
    reference: bool = False
    backend: str = "pocket"
    kokoro_voice: str = "af_heart"

    @classmethod
    def read(cls):
        threads = int(environ.get("TTS_CPU_THREADS", "2"))
        if not 1 <= threads <= 32:
            raise ValueError("TTS_CPU_THREADS must be between 1 and 32")
        return cls(
            environ.get("TTS_MODEL", "english"),
            threads,
            environ.get("TTS_VOICE", "alba"),
            backend=environ.get("TTS_BACKEND", "pocket").strip().lower(),
            kokoro_voice=environ.get("KOKORO_TTS_VOICE", "af_heart").strip(),
        )
