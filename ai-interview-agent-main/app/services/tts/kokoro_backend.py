from __future__ import annotations

import io
import wave
from typing import Any

# One KPipeline per (lang_code, device_key) — first request loads weights (slow).
_pipeline_cache: dict[str, Any] = {}


def _device_kw(device: str | None) -> str | None:
    d = (device or "").strip().lower()
    if d in ("", "auto"):
        return None
    if d in ("cpu", "cuda", "mps"):
        return d
    return None


def get_kokoro_pipeline(lang_code: str, device: str | None = None):
    from kokoro import KPipeline

    dev = _device_kw(device)
    key = f"{lang_code}:{dev or 'auto'}"
    if key not in _pipeline_cache:
        _pipeline_cache[key] = KPipeline(lang_code=lang_code, device=dev)
    return _pipeline_cache[key]


def synthesize_wav_kokoro(
    text: str,
    *,
    lang_code: str,
    voice: str,
    speed: float = 1.0,
    device: str | None = None,
) -> bytes:
    """Return mono 24 kHz WAV bytes. Requires `pip install kokoro` (+ misaki[zh] for Chinese)."""
    import numpy as np

    pipeline = get_kokoro_pipeline(lang_code, device=device)
    gen = pipeline(text, voice=voice, speed=speed, split_pattern=r"\n+")
    chunks: list[Any] = []
    for result in gen:
        if result.audio is None:
            continue
        a = result.audio.detach().cpu().numpy()
        if a.ndim > 1:
            a = a.flatten()
        chunks.append(a.astype(np.float32, copy=False))
    if not chunks:
        raise RuntimeError("Kokoro produced no audio (empty text or G2P skipped all tokens?)")
    audio = np.concatenate(chunks)
    audio_i16 = np.clip(audio * 32767.0, -32768, 32767).astype(np.int16)
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(24000)
        wav.writeframes(audio_i16.tobytes())
    return buf.getvalue()


def kokoro_available() -> bool:
    try:
        import kokoro  # noqa: F401

        return True
    except ImportError:
        return False
