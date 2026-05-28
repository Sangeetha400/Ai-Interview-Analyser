from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol, runtime_checkable


@dataclass
class TranscriptResult:
    text: str
    confidence: float | None = None  # 0..1 when known


@runtime_checkable
class STTProvider(Protocol):
    """Speech-to-text: input arbitrary browser-recorded blob (e.g. webm), return transcript."""

    async def transcribe(self, audio_bytes: bytes, *, content_type: str | None, language: str | None = None) -> TranscriptResult:
        ...
