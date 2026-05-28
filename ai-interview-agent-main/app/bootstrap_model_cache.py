"""Set Hugging Face / model cache env before Kokoro or hub downloads run."""

from __future__ import annotations

import os
import sys
from pathlib import Path


def apply_model_cache_env() -> None:
    """Populate HF_HOME (and friends) from Settings, shell env, or Windows E: default."""
    from app.config import get_settings

    s = get_settings()
    configured = (getattr(s, "hf_home", None) or "").strip()
    if configured:
        root = Path(configured).expanduser()
        root.mkdir(parents=True, exist_ok=True)
        os.environ["HF_HOME"] = str(root.resolve())
        return
    if os.environ.get("HF_HOME") or os.environ.get("HUGGINGFACE_HUB_CACHE"):
        return
    if sys.platform != "win32":
        return
    e = Path("E:/")
    if not (e.exists() and e.is_dir()):
        return
    root = Path("E:/modelcache/huggingface")
    root.mkdir(parents=True, exist_ok=True)
    os.environ["HF_HOME"] = str(root.resolve())
