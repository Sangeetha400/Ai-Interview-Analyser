from __future__ import annotations

from unittest.mock import patch

from fastapi.testclient import TestClient

from app.config import get_settings
from app.main import app
from app.services.stt.sensevoice_http import _strip_sensevoice_rich_tokens

client = TestClient(app)


def test_api_config():
    r = client.get("/api/config")
    assert r.status_code == 200
    j = r.json()
    assert "transcribe_auto_submit" in j
    assert "tts_enabled" in j
    assert "tts_backend" in j
    assert "tts_auto_play_question" in j
    assert "stt_backend" in j


def test_tts_disabled_when_not_kokoro(monkeypatch):
    monkeypatch.setenv("TTS_BACKEND", "browser")
    get_settings.cache_clear()
    r = client.post("/api/tts", data={"text": "hello", "locale": "en"})
    assert r.status_code == 503


def test_prepare_tts_text():
    from app.services.tts.text import prepare_tts_text

    plain = prepare_tts_text("<strong>x</strong> hello", 100)
    assert "<" not in plain and "hello" in plain
    s = prepare_tts_text("〔追问·仍属本题〕真正的问题", 500)
    assert s == "真正的问题"


def test_transcribe_requires_session():
    r = client.post(
        "/api/sessions/00000000-0000-0000-0000-000000000000/transcribe",
        files={"audio": ("a.webm", b"x", "audio/webm")},
    )
    assert r.status_code == 404


def test_transcribe_fake_stt():
    get_settings.cache_clear()
    cre = client.post("/api/sessions", data={})
    assert cre.status_code == 200
    sid = cre.json()["session_id"]
    r = client.post(
        f"/api/sessions/{sid}/transcribe",
        files={"audio": ("a.webm", b"fake-bytes", "audio/webm")},
    )
    assert r.status_code == 200
    j = r.json()
    assert "text" in j
    assert "FakeSTT" in j["text"] or len(j["text"]) > 0
    assert "confidence" in j


def test_audio_upload_alias():
    get_settings.cache_clear()
    cre = client.post("/api/sessions", data={})
    sid = cre.json()["session_id"]
    r = client.post(
        "/api/audio/upload",
        data={"session_id": sid},
        files={"audio": ("a.webm", b"x", "audio/webm")},
    )
    assert r.status_code == 200
    assert "text" in r.json()


class _MockSenseVoiceResponse:
    status_code = 200
    text = ""

    def json(self):
        return {"result": [{"text": "sensevoice_ok", "key": "answer.webm"}]}


class _MockAsyncHttpClient:
    def __init__(self, *args, **kwargs):
        pass

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return None

    async def post(self, url, files=None, data=None):
        return _MockSenseVoiceResponse()


def test_strip_sensevoice_rich_tokens():
    raw = "<|zh|><|NEUTRAL|><|Speech|><|woitn|>你好世界"
    assert _strip_sensevoice_rich_tokens(raw) == "你好世界"


def test_transcribe_sensevoice_http_mocked(monkeypatch):
    monkeypatch.setenv("STT_BACKEND", "sensevoice_http")
    monkeypatch.setenv("SENSEVOICE_BASE_URL", "http://127.0.0.1:50000")
    get_settings.cache_clear()

    with patch("app.services.stt.sensevoice_http.httpx.AsyncClient", _MockAsyncHttpClient):
        cre = client.post("/api/sessions", data={})
        assert cre.status_code == 200
        sid = cre.json()["session_id"]
        r = client.post(
            f"/api/sessions/{sid}/transcribe",
            files={"audio": ("answer.webm", b"dummy", "audio/webm")},
        )
    assert r.status_code == 200
    assert r.json()["text"] == "sensevoice_ok"
