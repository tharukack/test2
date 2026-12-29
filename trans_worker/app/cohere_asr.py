"""Cohere Transcribe 2 inference for the Redis ASR worker."""

from math import gcd

import torch
from scipy.signal import resample_poly
from transformers import AutoModelForSpeechSeq2Seq, AutoProcessor


class CohereASR:
    sample_rate = 16_000

    def __init__(self, model_id, device):
        if not model_id:
            raise ValueError("ASR_MODEL is required for Cohere")

        dtype = torch.float32
        if device == "cuda":
            dtype = (
                torch.bfloat16
                if torch.cuda.is_bf16_supported(including_emulation=False)
                else torch.float16
            )

        self.processor = AutoProcessor.from_pretrained(model_id)
        self.model = AutoModelForSpeechSeq2Seq.from_pretrained(model_id, dtype=dtype)
        self.model.to(device).eval()

    def prepare_audio(self, audio, sample_rate):
        if sample_rate <= 0 or not audio.size:
            raise ValueError("Cohere requires nonempty audio with a positive sample rate")
        if sample_rate == self.sample_rate:
            return audio
        divisor = gcd(self.sample_rate, sample_rate)
        return resample_poly(audio, self.sample_rate // divisor, sample_rate // divisor)

    @torch.inference_mode()
    def transcribe(self, batch):
        inputs = self.processor.apply_transcription_request(
            batch, language="en", transcript_mode="verbatim",
        ).to(self.model.device, dtype=self.model.dtype)
        tokens = self.model.generate(**inputs)
        texts = self.processor.decode(
            tokens, skip_special_tokens=True, audio_chunk_index=inputs["audio_chunk_index"],
        )
        if len(texts) != len(batch):
            raise RuntimeError("Cohere returned a different number of transcripts than utterances")
        return texts
