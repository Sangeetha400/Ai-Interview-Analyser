from __future__ import annotations

import asyncio
import base64
import email.utils
import hashlib
import hmac
import json
import logging
from datetime import datetime, timezone
from typing import Any
from urllib.parse import quote, urlencode, urlparse

import websockets

from app.services.stt.base import TranscriptResult

_log = logging.getLogger(__name__)

XFYUN_IAT_URL = "wss://iat-api.xfyun.cn/v2/iat"
CHUNK_BYTES = 1280  # 40ms @ 16kHz mono s16le per iFlytek doc


def assemble_iat_auth_url(hosturl: str, api_key: str, api_secret: str) -> str:
    ul = urlparse(hosturl)
    host = ul.hostname or ul.netloc.split("@")[-1]
    path = ul.path or "/v2/iat"
    if not path.startswith("/"):
        path = "/" + path
    date = email.utils.format_datetime(datetime.now(timezone.utc), usegmt=True)
    sign_string = f"host: {host}\ndate: {date}\nGET {path} HTTP/1.1"
    signature_sha = hmac.new(api_secret.encode("utf-8"), sign_string.encode("utf-8"), hashlib.sha256).digest()
    signature = base64.b64encode(signature_sha).decode("utf-8")
    authorization_origin = (
        f'api_key="{api_key}", algorithm="hmac-sha256", '
        f'headers="host date request-line", signature="{signature}"'
    )
    authorization = base64.b64encode(authorization_origin.encode("utf-8")).decode("utf-8")
    params = {
        "authorization": authorization,
        "date": date,
        "host": host,
    }
    base = f"{ul.scheme}://{host}{path}"
    return f"{base}?{urlencode(params, quote_via=quote)}"


def _ws_to_str(ws: list[dict[str, Any]] | None) -> str:
    if not ws:
        return ""
    parts: list[str] = []
    for item in ws:
        for cw in item.get("cw") or []:
            w = cw.get("w")
            if w:
                parts.append(str(w))
    return "".join(parts)


def _merge_iat_messages(messages: list[dict[str, Any]]) -> str:
    buf: list[str] = []
    last_err: str | None = None
    for j in messages:
        code = j.get("code")
        if code != 0:
            last_err = j.get("message") or str(code)
            continue
        data = j.get("data") or {}
        result = data.get("result")
        if not result:
            continue
        frag = _ws_to_str(result.get("ws"))
        if frag:
            buf.append(frag)
    text = "".join(buf)
    if not text.strip() and last_err:
        raise RuntimeError(f"iFlytek IAT error: {last_err}")
    return text.strip()


async def transcribe_pcm_single_session(app_id: str, api_key: str, api_secret: str, pcm: bytes) -> TranscriptResult:
    if not pcm:
        return TranscriptResult(text="", confidence=None)
    url = assemble_iat_auth_url(XFYUN_IAT_URL, api_key, api_secret)
    messages_out: list[dict[str, Any]] = []

    async with websockets.connect(url, max_size=None) as ws:
        first = True
        for i in range(0, len(pcm), CHUNK_BYTES):
            chunk = pcm[i : i + CHUNK_BYTES]
            audio_b64 = base64.b64encode(chunk).decode("ascii")
            if first:
                payload: dict[str, Any] = {
                    "common": {"app_id": app_id},
                    "business": {
                        "language": "zh_cn",
                        "domain": "iat",
                        "accent": "mandarin",
                    },
                    "data": {
                        "status": 0,
                        "format": "audio/L16;rate=16000",
                        "encoding": "raw",
                        "audio": audio_b64,
                    },
                }
                first = False
            else:
                payload = {
                    "data": {
                        "status": 1,
                        "format": "audio/L16;rate=16000",
                        "encoding": "raw",
                        "audio": audio_b64,
                    }
                }
            await ws.send(json.dumps(payload))

        await ws.send(json.dumps({"data": {"status": 2}}))

        while True:
            try:
                raw = await asyncio.wait_for(ws.recv(), timeout=20.0)
            except asyncio.TimeoutError:
                break
            except websockets.exceptions.ConnectionClosed:
                break
            try:
                messages_out.append(json.loads(raw))
            except json.JSONDecodeError:
                break

    text = _merge_iat_messages(messages_out)
    return TranscriptResult(text=text, confidence=None)
