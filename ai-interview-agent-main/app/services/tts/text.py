from __future__ import annotations

import re


def prepare_tts_text(raw: str, max_chars: int) -> str:
    """Strip markup / rich tokens and cap length for TTS input."""
    s = re.sub(r"<[^>]+>", " ", raw)
    s = re.sub(r"\s+", " ", s).strip()
    for prefix in ("〔追问·仍属本题〕", "[Follow-up · Same Question]"):
        if s.startswith(prefix):
            s = s[len(prefix) :].lstrip()
            break
    if len(s) > max_chars:
        s = s[: max_chars - 1].rstrip() + "…"
    return s
