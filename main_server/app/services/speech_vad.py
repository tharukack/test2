"""Server-side Silero endpointing for a single 16 kHz PCM stream."""

from collections import deque
from functools import lru_cache
from importlib.metadata import distribution
import os

import numpy as np


WINDOW_SAMPLES = 512
WINDOW_BYTES = WINDOW_SAMPLES * 2
SPEECH_THRESHOLD = 0.50
BARGE_IN_THRESHOLD = 0.65
BARGE_IN_WINDOWS = 2  # 64 ms
PRE_ROLL_WINDOWS = 5  # 160 ms
END_SILENCE_WINDOWS = 15  # 480 ms
MAX_TURN_BYTES = 30 * 16_000 * 2


@lru_cache(maxsize=1)
def load_silero():
    import onnxruntime

    model_path = os.getenv("SILERO_VAD_MODEL_PATH") or distribution("silero-vad").locate_file(
        "silero_vad/data/silero_vad.onnx"
    )
    options = onnxruntime.SessionOptions()
    options.inter_op_num_threads = 1
    options.intra_op_num_threads = 1
    return onnxruntime.InferenceSession(
        str(model_path), sess_options=options, providers=["CPUExecutionProvider"]
    )


class SileroStream:
    def __init__(self, model):
        self.model = model
        self.state = np.zeros((2, 1, 128), dtype=np.float32)
        self.context = np.zeros(64, dtype=np.float32)
        self.rate = np.array(16_000, dtype=np.int64)

    def probability(self, pcm: bytes) -> float:
        samples = np.frombuffer(pcm, dtype="<i2").astype(np.float32) / 32768.0
        audio = np.concatenate((self.context, samples))
        probability, self.state = self.model.run(
            None, {"input": audio[None, :], "state": self.state, "sr": self.rate}
        )
        self.context = audio[-64:].copy()
        return float(probability.item())


class SpeechEndpoint:
    """Silero uses 32 ms windows. Mobile frames arrive every 20 ms."""

    def __init__(self, detector: SileroStream):
        self.detector = detector
        self.reset_capture()

    def reset_capture(self):
        self.partial = bytearray()
        self.pre_roll = deque(maxlen=PRE_ROLL_WINDOWS)
        self.audio: bytearray | None = None
        self.quiet = 0
        self.speech_windows = 0
        self.start_windows = 0

    def feed(self, frame: bytes, *, playback_active: bool = False) -> list[tuple[str, bytes]]:
        self.partial.extend(frame)
        events = []
        start_threshold = BARGE_IN_THRESHOLD if playback_active else SPEECH_THRESHOLD
        required_windows = BARGE_IN_WINDOWS if playback_active else 1
        while len(self.partial) >= WINDOW_BYTES:
            window = bytes(self.partial[:WINDOW_BYTES])
            del self.partial[:WINDOW_BYTES]
            probability = self.detector.probability(window)
            if self.audio is None:
                self.start_windows = self.start_windows + 1 if probability >= start_threshold else 0
                if self.start_windows < required_windows:
                    self.pre_roll.append(window)
                    continue
                self.audio = bytearray(b"".join(self.pre_roll))
                self.pre_roll.clear()
                # Earlier qualifying windows are already in the pre-roll.
                self.speech_windows = self.start_windows - 1
                self.start_windows = 0
                events.append(("started", b""))

            self.audio.extend(window)
            self.speech_windows += probability >= SPEECH_THRESHOLD
            self.quiet = self.quiet + 1 if probability < 0.35 else 0
            silence = self.quiet >= END_SILENCE_WINDOWS
            if not silence and len(self.audio) < MAX_TURN_BYTES:
                continue

            audio = bytes(self.audio[:MAX_TURN_BYTES])
            if silence:
                # Keep 64 ms after speech for the recognizer and retain a new pre-roll.
                self.pre_roll.extend(
                    self.audio[offset : offset + WINDOW_BYTES]
                    for offset in range(len(self.audio) - PRE_ROLL_WINDOWS * WINDOW_BYTES,
                                        len(self.audio), WINDOW_BYTES)
                )
                audio = audio[: -(self.quiet - 2) * WINDOW_BYTES]
            elif len(self.audio) > MAX_TURN_BYTES:
                self.pre_roll.append(bytes(self.audio[MAX_TURN_BYTES:]))
            events.append(("ended", audio if self.speech_windows >= 3 else b""))
            self.audio = None
            self.quiet = self.speech_windows = 0
        return events
