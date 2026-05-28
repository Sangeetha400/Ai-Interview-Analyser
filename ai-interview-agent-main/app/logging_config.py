"""终端进度日志。logger 名：ai_interview.progress

环境变量 / .env：LOG_LEVEL=DEBUG|INFO|WARNING
"""

from __future__ import annotations

import logging
import sys

_PROGRESS = "ai_interview.progress"


def setup_logging(level_name: str | None = None) -> None:
    name = (level_name or "INFO").strip().upper()
    level = getattr(logging, name, logging.INFO)
    log = logging.getLogger(_PROGRESS)
    log.setLevel(level)
    if not log.handlers:
        h = logging.StreamHandler(sys.stderr)
        h.setLevel(level)
        h.setFormatter(logging.Formatter("%(asctime)s [%(levelname)s] [interview] %(message)s", "%H:%M:%S"))
        log.addHandler(h)
    log.propagate = False


def get_progress_logger() -> logging.Logger:
    return logging.getLogger(_PROGRESS)
