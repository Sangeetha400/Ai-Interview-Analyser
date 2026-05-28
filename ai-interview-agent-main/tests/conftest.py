"""Force FakeSTT in tests so ffmpeg / Xfyun are not required."""

import pytest


@pytest.fixture(autouse=True)
def _stt_fake(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("STT_BACKEND", "fake")
    from app.config import get_settings

    get_settings.cache_clear()
