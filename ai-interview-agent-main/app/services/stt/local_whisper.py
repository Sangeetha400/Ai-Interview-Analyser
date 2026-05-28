from __future__ import annotations

import asyncio
import subprocess
import tempfile
from pathlib import Path

from app.services.stt.audio_pcm import webm_to_pcm_s16le_16k_mono
from app.services.stt.base import STTProvider, TranscriptResult


class LocalWhisperSTT:
    """Optional local STT via faster-whisper (lazy import, runs in thread pool)."""

    def __init__(self, model_size: str = "base") -> None:
        self.model_size = model_size
        self._model = None

    def _get_model(self):
        if self._model is None:
            try:
                from faster_whisper import WhisperModel
            except ImportError as e:
                raise RuntimeError(
                    "STT_BACKEND=local_whisper requires: pip install faster-whisper"
                ) from e
            self._model = WhisperModel(self.model_size, device="cpu", compute_type="int8")
        return self._model

    def _transcribe_sync(self, audio_bytes: bytes) -> TranscriptResult:
        pcm = webm_to_pcm_s16le_16k_mono(audio_bytes)
        if not pcm:
            return TranscriptResult(text="", confidence=None)
        with tempfile.NamedTemporaryFile(suffix=".pcm", delete=False) as fpcm:
            fpcm.write(pcm)
            pcm_path = fpcm.name
        wav_path = pcm_path + ".wav"
        try:
            subprocess.run(
                [
                    "ffmpeg",
                    "-nostdin",
                    "-hide_banner",
                    "-loglevel",
                    "error",
                    "-f",
                    "s16le",
                    "-ar",
                    "16000",
                    "-ac",
                    "1",
                    "-i",
                    pcm_path,
                    "-y",
                    wav_path,
                ],
                capture_output=True,
                check=True,
                timeout=120,
            )
            model = self._get_model()
            segments, info = model.transcribe(wav_path, language="zh")
            text = "".join(s.text for s in segments).strip()
            conf = getattr(info, "language_probability", None)
            return TranscriptResult(text=text, confidence=float(conf) if conf is not None else None)
        finally:
            Path(pcm_path).unlink(missing_ok=True)
            Path(wav_path).unlink(missing_ok=True)

    async def transcribe(self, audio_bytes: bytes, *, content_type: str | None, language: str | None = None) -> TranscriptResult:
        _ = content_type, language
        return await asyncio.to_thread(self._transcribe_sync, audio_bytes)
