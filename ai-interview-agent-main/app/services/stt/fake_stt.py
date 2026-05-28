from __future__ import annotations

from app.services.stt.base import STTProvider, TranscriptResult


class FakeSTT:
    """Returns fixed text for tests and dev without credentials."""

    async def transcribe(self, audio_bytes: bytes, *, content_type: str | None, language: str | None = None) -> TranscriptResult:
        _ = audio_bytes, content_type, language
        return TranscriptResult(
            text="（FakeSTT）这是一段模拟的语音转写结果，用于无密钥本地调试。",
            confidence=1.0,
        )
