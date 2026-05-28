from __future__ import annotations

import logging

from app.config import get_settings
from app.services.stt.audio_pcm import webm_to_pcm_s16le_16k_mono
from app.services.stt.base import STTProvider, TranscriptResult
from app.services.stt.fake_stt import FakeSTT
from app.services.stt.local_whisper import LocalWhisperSTT
from app.services.stt.sensevoice_http import SenseVoiceHttpSTT
from app.services.stt.vad_segment import segment_pcm_s16le_16k_mono
from app.services.stt.xfyun_iat import transcribe_pcm_single_session

_log = logging.getLogger(__name__)


class XfyunSTT:
    def __init__(self, app_id: str, api_key: str, api_secret: str, *, use_vad: bool = True) -> None:
        self.app_id = app_id
        self.api_key = api_key
        self.api_secret = api_secret
        self.use_vad = use_vad

    async def transcribe(self, audio_bytes: bytes, *, content_type: str | None, language: str | None = None) -> TranscriptResult:
        s = get_settings()
        if (s.stt_long_audio_strategy or "vad").lower() == "file":
            from app.services.stt.xfyun_file_fallback import transcribe_long_audio_via_file_api

            await transcribe_long_audio_via_file_api()  # raises: not implemented
        pcm = webm_to_pcm_s16le_16k_mono(audio_bytes)
        segments = segment_pcm_s16le_16k_mono(pcm, use_vad=self.use_vad)
        parts: list[str] = []
        for seg in segments:
            if not seg:
                continue
            r = await transcribe_pcm_single_session(self.app_id, self.api_key, self.api_secret, seg)
            if r.text:
                parts.append(r.text)
        return TranscriptResult(text=" ".join(parts), confidence=None)


def get_stt() -> STTProvider:
    s = get_settings()
    backend = (s.stt_backend or "sensevoice_http").lower().strip()
    if backend == "xfyun":
        if s.xfyun_app_id and s.xfyun_api_key and s.xfyun_api_secret:
            return XfyunSTT(
                s.xfyun_app_id,
                s.xfyun_api_key,
                s.xfyun_api_secret,
                use_vad=s.stt_use_vad_segment,
            )
        _log.warning("STT_BACKEND=xfyun but credentials incomplete; using FakeSTT")
        return FakeSTT()
    if backend == "local_whisper":
        return LocalWhisperSTT(model_size=s.whisper_model_size)
    if backend in ("sensevoice_http", "sensevoice"):
        base = (s.sensevoice_base_url or "").strip()
        if base:
            return SenseVoiceHttpSTT()
        _log.warning("STT_BACKEND=sensevoice_http but sensevoice_base_url empty; using FakeSTT")
        return FakeSTT()
    return FakeSTT()


async def transcribe_audio_bytes(audio_bytes: bytes, *, content_type: str | None, language: str | None = None) -> TranscriptResult:
    return await get_stt().transcribe(audio_bytes, content_type=content_type, language=language)
