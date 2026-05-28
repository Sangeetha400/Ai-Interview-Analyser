from __future__ import annotations

import json
import re
from typing import Any

# SenseVoice 富文本标签：语种/情感/事件等，与 SenseVoice api.py 中 regex 一致
_SENSEVOICE_RICH_TOKEN_RE = re.compile(r"<\|.*?\|>")

import httpx

from app.config import get_settings
from app.services.stt.base import STTProvider, TranscriptResult


class SenseVoiceSTTError(Exception):
    """SenseVoice HTTP 错误，携带上游状态码与可读说明。"""

    def __init__(self, status_code: int, message: str) -> None:
        self.status_code = status_code
        super().__init__(message)


def _detail_from_body(body: str) -> str:
    try:
        data = json.loads(body)
        d = data.get("detail")
        if isinstance(d, str):
            return d
        if isinstance(d, list) and d:
            first = d[0]
            if isinstance(first, dict) and "msg" in first:
                return str(first.get("msg", body))
    except (json.JSONDecodeError, TypeError):
        pass
    return (body or "")[:800]


def _strip_sensevoice_rich_tokens(s: str) -> str:
    """去掉 <|zh|><|NEUTRAL|><|Speech|> 等标签，避免多段拼接后仍残留在正文里。"""
    if not s:
        return ""
    t = _SENSEVOICE_RICH_TOKEN_RE.sub("", s)
    return t.strip()


class SenseVoiceHttpSTT:
    """将原始录音字节转发到本机/内网 SenseVoice FastAPI 服务。"""

    async def transcribe(self, audio_bytes: bytes, *, content_type: str | None, language: str | None = None) -> TranscriptResult:
        if not audio_bytes:
            return TranscriptResult(text="", confidence=None)

        s = get_settings()
        base = (s.sensevoice_base_url or "").strip().rstrip("/")
        if not base:
            raise RuntimeError("sensevoice_base_url 未配置")

        url = f"{base}/api/v1/asr"
        filename = (s.sensevoice_upload_filename or "answer.webm").strip() or "answer.webm"
        ctype = content_type or "application/octet-stream"
        timeout = httpx.Timeout(s.sensevoice_timeout_sec)
        lang = (language or "zh").strip().lower() or "zh"
        if lang not in ("zh", "en", "auto", "yue", "ja", "ko", "nospeech"):
            lang = "zh"

        files = [("files", (filename, audio_bytes, ctype))]
        data = {"lang": lang}

        try:
            async with httpx.AsyncClient(timeout=timeout) as client:
                resp = await client.post(url, files=files, data=data)
        except httpx.ConnectError as e:
            raise RuntimeError(
                f"无法连接 SenseVoice 服务 ({url})。请先启动 uvicorn，并检查 SENSEVOICE_BASE_URL。"
            ) from e
        except httpx.TimeoutException as e:
            raise RuntimeError(
                "SenseVoice 转写超时。可增大 SENSEVOICE_TIMEOUT_SEC，或缩短录音/SenseVoice 切段秒数。"
            ) from e

        if resp.status_code == 422:
            raise SenseVoiceSTTError(422, _detail_from_body(resp.text))
        if resp.status_code == 507:
            raise SenseVoiceSTTError(507, _detail_from_body(resp.text))
        if resp.status_code >= 400:
            raise SenseVoiceSTTError(resp.status_code, _detail_from_body(resp.text))

        try:
            payload: dict[str, Any] = resp.json()
        except json.JSONDecodeError as e:
            raise RuntimeError(f"SenseVoice 返回非 JSON: {resp.text[:300]}") from e

        rows = payload.get("result")
        if not isinstance(rows, list) or not rows:
            return TranscriptResult(text="", confidence=None)

        first = rows[0]
        if not isinstance(first, dict):
            return TranscriptResult(text="", confidence=None)

        # 优先用已后处理的 text；再剥一遍标签（服务端多段 merge 时偶发残留）
        text = _strip_sensevoice_rich_tokens(str(first.get("text") or ""))
        if not text and isinstance(first.get("clean_text"), str):
            text = _strip_sensevoice_rich_tokens(first["clean_text"])
        return TranscriptResult(text=text, confidence=None)
