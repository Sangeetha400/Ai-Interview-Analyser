from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from app.config import get_settings
from app.schemas.context import InterviewContext


class SessionStore:
    def __init__(self, base: Path | None = None) -> None:
        self.base = base or get_settings().data_dir
        self.base.mkdir(parents=True, exist_ok=True)

    def session_dir(self, session_id: str) -> Path:
        return self.base / session_id

    def save_context(self, ctx: InterviewContext) -> None:
        d = self.session_dir(ctx.session_id)
        d.mkdir(parents=True, exist_ok=True)
        path = d / "session.json"
        path.write_text(ctx.model_dump_json(indent=2), encoding="utf-8")

    def load_context(self, session_id: str) -> InterviewContext | None:
        path = self.session_dir(session_id) / "session.json"
        if not path.is_file():
            return None
        return InterviewContext.model_validate_json(path.read_text(encoding="utf-8"))

    def append_event(self, session_id: str, event: dict[str, Any]) -> None:
        d = self.session_dir(session_id)
        d.mkdir(parents=True, exist_ok=True)
        line = json.dumps(event, ensure_ascii=False) + "\n"
        with (d / "session_events.jsonl").open("a", encoding="utf-8") as f:
            f.write(line)

    def save_upload(self, session_id: str, filename: str, data: bytes) -> Path:
        d = self.session_dir(session_id)
        d.mkdir(parents=True, exist_ok=True)
        safe = filename.replace("..", "_").replace("/", "_")
        path = d / safe
        path.write_bytes(data)
        return path
