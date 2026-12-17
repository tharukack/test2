"""Runtime settings for the CPU Pocket TTS worker."""
from dataclasses import dataclass
from os import environ


@dataclass(frozen=True)
class VoiceConfig:
    model: str
    threads: int
    conditioning: str
    reference: bool = False

    @classmethod
    def read(cls):
        threads = int(environ.get("TTS_CPU_THREADS", "2"))
        if not 1 <= threads <= 32:
            raise ValueError("TTS_CPU_THREADS must be between 1 and 32")
        return cls(environ.get("TTS_MODEL", "english"), threads, environ.get("TTS_VOICE", "alba"))
