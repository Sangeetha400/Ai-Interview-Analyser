"""
讯飞「录音文件转写」等为异步 HTTP / 长音频方案，需单独开通产品与密钥。

当前版本未内置 HTTP 文件转写客户端；长音频默认走 VAD + 多段流式听写（见 vad_segment + xfyun_iat）。

若后续接入，可在此模块实现 upload + order_id 轮询，并在 factory 中按配置 `stt_long_audio_strategy=file` 调用。
"""

from __future__ import annotations


class XfyunFileTranscribeNotConfiguredError(RuntimeError):
    pass


async def transcribe_long_audio_via_file_api(*_args, **_kwargs) -> None:
    raise XfyunFileTranscribeNotConfiguredError(
        "XFYUN file-based transcription is not implemented. "
        "Use STT VAD segmentation (default) or implement this module per 讯飞开放平台「录音文件转写」文档."
    )
