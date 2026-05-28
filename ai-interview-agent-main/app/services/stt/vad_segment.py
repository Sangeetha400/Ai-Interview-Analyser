from __future__ import annotations

import logging

_log = logging.getLogger(__name__)

RATE = 16000
BYTES_PER_SAMPLE = 2
FRAME_MS = 30
FRAME_BYTES = (RATE * FRAME_MS // 1000) * BYTES_PER_SAMPLE  # 960


def _pad_to_frames(pcm: bytes) -> bytes:
    rem = len(pcm) % FRAME_BYTES
    if rem == 0:
        return pcm
    return pcm + bytes(FRAME_BYTES - rem)


def split_pcm_fixed(pcm: bytes, max_bytes: int) -> list[bytes]:
    if not pcm:
        return []
    out: list[bytes] = []
    for i in range(0, len(pcm), max_bytes):
        chunk = pcm[i : i + max_bytes]
        if chunk:
            out.append(chunk)
    return out


def segment_pcm_s16le_16k_mono(
    pcm: bytes,
    *,
    max_segment_seconds: float = 55.0,
    use_vad: bool = True,
) -> list[bytes]:
    """
    Split PCM into segments <= max_segment_seconds for iFlytek IAT (~60s cap per session).
    Uses webrtcvad when available; otherwise fixed-size splits.
    """
    if not pcm:
        return []
    max_bytes = int(max_segment_seconds * RATE * BYTES_PER_SAMPLE)
    pcm = _pad_to_frames(pcm)
    if len(pcm) <= max_bytes:
        return [pcm]

    if not use_vad:
        return split_pcm_fixed(pcm, max_bytes)

    try:
        import webrtcvad
    except ImportError:
        _log.warning(
            "webrtcvad 未安装（可选依赖）：长音频将按固定时长窗口切分，仍满足讯飞单路≤60s。"
            "若需按静音切段，请自行安装 webrtcvad（Windows 需安装 MSVC Build Tools 后再 pip install）。"
        )
        return split_pcm_fixed(pcm, max_bytes)

    vad = webrtcvad.Vad(2)
    n_frames = len(pcm) // FRAME_BYTES
    voiced: list[bool] = []
    for i in range(n_frames):
        frame = pcm[i * FRAME_BYTES : (i + 1) * FRAME_BYTES]
        voiced.append(vad.is_speech(frame, RATE))

    min_silence_ms = 300
    min_silence_frames = max(1, min_silence_ms // FRAME_MS)

    segments_idx: list[tuple[int, int]] = []
    in_speech = False
    start = 0
    silence_run = 0

    for i, v in enumerate(voiced):
        if v:
            if not in_speech:
                start = i
                in_speech = True
            silence_run = 0
        else:
            if in_speech:
                silence_run += 1
                if silence_run >= min_silence_frames:
                    end = i - silence_run + 1
                    if end > start:
                        segments_idx.append((start, end))
                    in_speech = False
                    silence_run = 0

    if in_speech:
        segments_idx.append((start, n_frames))

    raw_segments = [pcm[a * FRAME_BYTES : b * FRAME_BYTES] for a, b in segments_idx if b > a]
    if not raw_segments:
        raw_segments = [pcm]

    out: list[bytes] = []
    for seg in raw_segments:
        if len(seg) <= max_bytes:
            out.append(seg)
            continue
        out.extend(split_pcm_fixed(seg, max_bytes))
    return out if out else [pcm]
