# Set the device with environment, default is cuda:0
# PowerShell 示例：
#   $env:SENSEVOICE_DEVICE="cuda:0"
#   $env:MODELSCOPE_CACHE="E:/modelscope"          # 模型缓存到 E 盘（须在 import model 前生效，本文件已设默认）
#   $env:SENSEVOICE_MODEL="iic/SenseVoiceSmall"  # 轻量版（默认）；勿改 Large 除非显存够
#   $env:FFMPEG_PATH="C:/path/to/ffmpeg.exe"     # m4a/webm 等需 ffmpeg（或把 ffmpeg 加入 PATH）
#   $env:SENSEVOICE_MAX_CHUNK_SECONDS="20"     # 显存不够再降到 15；越长每段显存占用越高
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

# ModelScope 下载目录：默认 E:/modelscope，避免占满 C 盘用户目录；可用环境变量覆盖。
if not os.environ.get("MODELSCOPE_CACHE"):
    os.environ["MODELSCOPE_CACHE"] = "E:/modelscope"

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import HTMLResponse
from typing_extensions import Annotated
from typing import List
from enum import Enum
import torchaudio
from model import SenseVoiceSmall
from funasr.utils.postprocess_utils import rich_transcription_postprocess
from io import BytesIO

import torch

TARGET_FS = 16000


def _ffmpeg_exe() -> str | None:
    p = (os.environ.get("FFMPEG_PATH") or "").strip().strip('"').strip("'")
    if p and Path(p).is_file():
        return str(Path(p).resolve())
    return shutil.which("ffmpeg")


def _load_audio_tensor(file_bytes: bytes, filename: str | None) -> tuple[torch.Tensor, int]:
    """返回 (waveform, sample_rate)，waveform 形状为 (channels, time)。"""
    try:
        return torchaudio.load(BytesIO(file_bytes))
    except Exception:
        pass
    ffmpeg = _ffmpeg_exe()
    if not ffmpeg:
        raise RuntimeError(
            "无法解码该音频格式（如 m4a）。请安装 ffmpeg 并加入 PATH，或设置环境变量 FFMPEG_PATH 指向 ffmpeg.exe"
        )
    suffix = Path(filename or "audio.bin").suffix.lower()
    if not suffix or len(suffix) > 8:
        suffix = ".m4a"
    with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as fin:
        fin.write(file_bytes)
        in_path = fin.name
    out_path = in_path + ".wav"
    try:
        subprocess.run(
            [
                ffmpeg,
                "-nostdin",
                "-hide_banner",
                "-loglevel",
                "error",
                "-i",
                in_path,
                "-f",
                "wav",
                "-acodec",
                "pcm_s16le",
                "-ac",
                "1",
                "-ar",
                str(TARGET_FS),
                "-y",
                out_path,
            ],
            check=True,
            timeout=300,
            capture_output=True,
        )
        return torchaudio.load(out_path)
    except subprocess.CalledProcessError as e:
        err = (e.stderr or b"").decode("utf-8", errors="replace")[:500]
        raise RuntimeError(f"ffmpeg 转码失败: {err}") from e
    finally:
        Path(in_path).unlink(missing_ok=True)
        Path(out_path).unlink(missing_ok=True)


def _max_chunk_samples() -> int:
    """单段最大采样点数；8GB 显存长音频建议 15～25 秒。"""
    sec = float(os.getenv("SENSEVOICE_MAX_CHUNK_SECONDS", "20"))
    sec = max(5.0, min(sec, 120.0))
    return int(TARGET_FS * sec)


def _split_wave_chunks(wave_1d: torch.Tensor, max_samples: int) -> list[torch.Tensor]:
    n = int(wave_1d.numel())
    if n <= max_samples:
        return [wave_1d]
    return [wave_1d[i : i + max_samples].contiguous() for i in range(0, n, max_samples)]


class Language(str, Enum):
    auto = "auto"
    zh = "zh"
    en = "en"
    yue = "yue"
    ja = "ja"
    ko = "ko"
    nospeech = "nospeech"


# 轻量：iic/SenseVoiceSmall（与 README 一致）。更大模型见 ModelScope 模型页，需自行换 ID 与显存。
model_dir = os.getenv("SENSEVOICE_MODEL", "iic/SenseVoiceSmall").strip() or "iic/SenseVoiceSmall"
m, kwargs = SenseVoiceSmall.from_pretrained(model=model_dir, device=os.getenv("SENSEVOICE_DEVICE", "cuda:0"))
m.eval()

regex = r"<\|.*\|>"

app = FastAPI()


@app.get("/", response_class=HTMLResponse)
async def root():
    return """
    <!DOCTYPE html>
    <html>
        <head>
            <meta charset=utf-8>
            <title>Api information</title>
        </head>
        <body>
            <a href='./docs'>Documents of API</a>
        </body>
    </html>
    """


@app.post("/api/v1/asr")
async def turn_audio_to_text(
    files: Annotated[List[UploadFile], File(description="wav or mp3 audios in 16KHz")],
    keys: Annotated[str, Form(description="name of each audio joined with comma")] = None,
    lang: Annotated[Language, Form(description="language of audio content")] = "auto",
):
    audios = []
    for file in files:
        raw = await file.read()
        try:
            data_or_path_or_list, audio_fs = _load_audio_tensor(raw, file.filename)
        except RuntimeError as e:
            raise HTTPException(status_code=422, detail=str(e)) from e

        # transform to target sample
        if audio_fs != TARGET_FS:
            resampler = torchaudio.transforms.Resample(orig_freq=audio_fs, new_freq=TARGET_FS)
            data_or_path_or_list = resampler(data_or_path_or_list)

        data_or_path_or_list = data_or_path_or_list.mean(0)
        audios.append(data_or_path_or_list)

    if lang == "":
        lang = "auto"

    if not keys:
        key = [f.filename for f in files]
    else:
        key = keys.split(",")

    lang_val = lang.value if isinstance(lang, Language) else str(lang)
    max_samples = _max_chunk_samples()
    merged: list[dict] = []

    for wave, k in zip(audios, key):
        chunks = _split_wave_chunks(wave, max_samples)
        parts: list[str] = []
        for i, ch in enumerate(chunks):
            seg_key = f"{k}__seg{i}"
            try:
                row_list, _meta = m.inference(
                    data_in=[ch],
                    language=lang_val,
                    use_itn=False,
                    ban_emo_unk=False,
                    key=[seg_key],
                    fs=TARGET_FS,
                    **kwargs,
                )
            except torch.cuda.OutOfMemoryError:
                if torch.cuda.is_available():
                    torch.cuda.empty_cache()
                raise HTTPException(
                    status_code=507,
                    detail=(
                        "GPU 显存不足。请设置环境变量 SENSEVOICE_MAX_CHUNK_SECONDS=10 或 15 后重启服务，"
                        "或改用 SENSEVOICE_DEVICE=cpu（较慢）。"
                    ),
                ) from None
            if torch.cuda.is_available():
                torch.cuda.empty_cache()
            if row_list:
                parts.append(str(row_list[0].get("text") or ""))
        sep = "" if lang_val in ("zh", "yue", "ja", "ko", "auto") else " "
        merged_text = sep.join(parts) if sep else "".join(parts)
        merged.append({"key": k, "text": merged_text})

    for it in merged:
        it["raw_text"] = it["text"]
        it["clean_text"] = re.sub(regex, "", it["text"], 0, re.MULTILINE)
        it["text"] = rich_transcription_postprocess(it["text"])
    return {"result": merged}


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="0.0.0.0", port=50000)
