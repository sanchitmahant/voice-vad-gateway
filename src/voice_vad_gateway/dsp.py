"""Telephony DSP pipeline: ITU-T G.711 mu-law <-> PCM16 and RMS/dBFS/ZCR VAD."""
from __future__ import annotations

import logging
import math
import os
import struct
from typing import Dict, List, Optional

from pydantic import BaseModel

logger = logging.getLogger(__name__)


class VadFrameResult(BaseModel):
    valid: bool
    encoding: str
    sample_count: int
    rms_amplitude: float = 0.0
    dbfs: float = -96.0
    zero_crossing_rate: float = 0.0
    is_speech: bool = False
    error: Optional[str] = None


def ulaw_to_pcm16(mulaw_bytes: bytes) -> bytes:
    """Decode ITU-T G.711 mu-law byte stream into little-endian signed 16-bit PCM."""
    if not mulaw_bytes:
        return b""
    out = bytearray(len(mulaw_bytes) * 2)
    for i, u_byte in enumerate(mulaw_bytes):
        u_val = (~u_byte) & 0xFF
        sign = u_val & 0x80
        exponent = (u_val >> 4) & 0x07
        mantissa = u_val & 0x0F
        sample = ((mantissa << 3) + 0x84) << exponent
        sample -= 0x84
        if sign != 0:
            sample = -sample
        sample = max(-32768, min(32767, sample))
        struct.pack_into("<h", out, i * 2, sample)
    return bytes(out)


def pcm16_to_ulaw(pcm_bytes: bytes) -> bytes:
    """Encode little-endian signed 16-bit PCM bytes into ITU-T G.711 mu-law."""
    if not pcm_bytes:
        return b""
    if len(pcm_bytes) % 2 != 0:
        raise ValueError(f"Invalid PCM16 length ({len(pcm_bytes)}); must be even")
    bias = 0x84
    clip = 32635
    out = bytearray(len(pcm_bytes) // 2)
    for idx, (sample,) in enumerate(struct.iter_unpack("<h", pcm_bytes)):
        sign = 0x80 if sample < 0 else 0
        mag = min(clip, abs(sample)) + bias
        exponent = 7
        mask = 0x4000
        while exponent > 0 and (mag & mask) == 0:
            exponent -= 1
            mask >>= 1
        mantissa = (mag >> (exponent + 3)) & 0x0F
        out[idx] = (~(sign | (exponent << 4) | mantissa)) & 0xFF
    return bytes(out)


def analyze_audio_chunk(
    audio_bytes: bytes,
    encoding: str = "pcm16",
    speech_threshold_dbfs: float = -35.0,
) -> VadFrameResult:
    """Compute RMS amplitude, dBFS energy, ZCR, and speech activity fail-closed."""
    if not audio_bytes:
        return VadFrameResult(valid=False, encoding=encoding, sample_count=0, error="Empty audio frame")

    if encoding == "mulaw":
        pcm_bytes = ulaw_to_pcm16(audio_bytes)
    elif encoding == "pcm16":
        if len(audio_bytes) % 2 != 0:
            return VadFrameResult(
                valid=False,
                encoding=encoding,
                sample_count=0,
                error=f"Invalid PCM16 byte length ({len(audio_bytes)}); must be even",
            )
        pcm_bytes = audio_bytes
    else:
        return VadFrameResult(
            valid=False,
            encoding=encoding,
            sample_count=0,
            error=f"Unsupported encoding: {encoding}",
        )

    n_samples = len(pcm_bytes) // 2
    samples = struct.unpack(f"<{n_samples}h", pcm_bytes)
    sq_sum = sum(s * s for s in samples)
    rms = math.sqrt(sq_sum / n_samples)
    dbfs = -96.0 if rms <= 1e-6 else round(max(-96.0, 20.0 * math.log10(rms / 32768.0)), 2)

    crossings = 0
    for i in range(1, n_samples):
        if (samples[i - 1] >= 0) != (samples[i] >= 0):
            crossings += 1
    zcr = round(crossings / max(1, n_samples - 1), 4)

    is_speech = dbfs >= speech_threshold_dbfs and 0.01 <= zcr <= 0.45
    return VadFrameResult(
        valid=True,
        encoding=encoding,
        sample_count=n_samples,
        rms_amplitude=round(rms, 2),
        dbfs=dbfs,
        zero_crossing_rate=zcr,
        is_speech=is_speech,
    )


class VoiceSessionProcessor:
    """Tracks streaming audio frames, speech counts, and fail-closed LLM readiness."""

    def __init__(self, system_prompt: Optional[str] = None) -> None:
        self.system_prompt = system_prompt or (
            "You are a concise voice assistant handling live telephony audio turns."
        )
        self.history: List[Dict[str, str]] = [{"role": "system", "content": self.system_prompt}]
        self.frames_processed = 0
        self.speech_frames = 0

    def process_chunk(self, audio_bytes: bytes, encoding: str = "mulaw") -> VadFrameResult:
        res = analyze_audio_chunk(audio_bytes, encoding=encoding)
        if res.valid:
            self.frames_processed += 1
            if res.is_speech:
                self.speech_frames += 1
        return res

    def check_llm_config(self) -> Dict[str, object]:
        """Fail closed when LLM credentials are absent rather than inventing replies."""
        api_key = os.getenv("GEMINI_API_KEY", "").strip() or os.getenv("GROQ_API_KEY", "").strip()
        if not api_key:
            return {"ok": False, "error": "LLM API key is not configured", "reply": ""}
        return {"ok": True, "error": None, "configured": True}
