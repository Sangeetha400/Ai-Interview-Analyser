from __future__ import annotations

import shutil
import subprocess
import tempfile
from pathlib import Path

from app.config import get_settings


class FFmpegNotFoundError(RuntimeError):
    pass


class AudioConvertError(RuntimeError):
    pass


def resolve_ffmpeg_executable() -> str | None:
    """PATH 中的 ffmpeg，或 .env 里 FFMPEG_PATH 指向的 ffmpeg.exe（或含 ffmpeg.exe 的目录）。"""
    raw = (get_settings().ffmpeg_path or "").strip().strip('"').strip("'")
    if not raw:
        return shutil.which("ffmpeg")

    candidates: list[Path] = []
    for variant in (raw, raw.replace("\\", "/")):
        p = Path(variant).expanduser()
        candidates.append(p)
        if p.is_dir():
            candidates.append(p / "ffmpeg.exe")

    for p in candidates:
        try:
            if p.is_file():
                return str(p.resolve())
        except OSError:
            continue
    return None


def ffmpeg_available() -> bool:
    return resolve_ffmpeg_executable() is not None


def webm_to_pcm_s16le_16k_mono(audio_bytes: bytes, suffix: str = ".webm") -> bytes:
    """Decode arbitrary container (webm/mp4/wav) to raw s16le mono 16kHz PCM using ffmpeg."""
    ffmpeg_exe = resolve_ffmpeg_executable()
    if not ffmpeg_exe:
        configured = (get_settings().ffmpeg_path or "").strip()
        if configured:
            raise FFmpegNotFoundError(
                "FFMPEG_PATH is set but no ffmpeg.exe was found there. Fix the path, or use "
                "forward slashes in .env (recommended on Windows): "
                "FFMPEG_PATH=C:/ffmpeg/bin/ffmpeg.exe — unquoted backslashes can break parsing."
            )
        raise FFmpegNotFoundError(
            "ffmpeg not found. Install ffmpeg, add its bin folder to PATH, or set FFMPEG_PATH in "
            ".env to the full path using forward slashes, e.g. FFMPEG_PATH=C:/ffmpeg/bin/ffmpeg.exe"
        )
    with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as fin:
        fin.write(audio_bytes)
        in_path = fin.name
    try:
        proc = subprocess.run(
            [
                ffmpeg_exe,
                "-nostdin",
                "-hide_banner",
                "-loglevel",
                "error",
                "-i",
                in_path,
                "-f",
                "s16le",
                "-ac",
                "1",
                "-ar",
                "16000",
                "-acodec",
                "pcm_s16le",
                "pipe:1",
            ],
            capture_output=True,
            timeout=120,
        )
        if proc.returncode != 0:
            err = (proc.stderr or b"").decode("utf-8", errors="replace")[:800]
            raise AudioConvertError(f"ffmpeg failed ({proc.returncode}): {err}")
        return proc.stdout
    finally:
        Path(in_path).unlink(missing_ok=True)
