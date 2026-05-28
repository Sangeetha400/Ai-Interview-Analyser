from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from app.schemas.context import InterviewContext
from app.storage.session_store import SessionStore


def utc_ts() -> str:
    return datetime.now(timezone.utc).isoformat()


def log_transition(
    ctx: InterviewContext,
    store: SessionStore,
    from_state: str,
    event: str,
    to_state: str,
    reason: str = "",
    meta: dict[str, Any] | None = None,
) -> None:
    row = {
        "ts": utc_ts(),
        "session_id": ctx.session_id,
        "from_state": from_state,
        "event": event,
        "to_state": to_state,
        "reason": reason,
        "meta": meta or {},
    }
    ctx.decision_log.append(row)
    store.append_event(ctx.session_id, row)


def transition(ctx: InterviewContext, store: SessionStore, new_state: str, event: str, reason: str = "", meta: dict | None = None) -> None:
    old = ctx.state
    ctx.state = new_state
    log_transition(ctx, store, old, event, new_state, reason=reason, meta=meta)
    ctx.touch()
