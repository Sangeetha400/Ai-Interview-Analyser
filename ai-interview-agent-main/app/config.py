from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

# 项目根目录（与 app/ 同级），保证从任意工作目录启动都能找到 .env
_PROJECT_ROOT = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=_PROJECT_ROOT / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    data_dir: Path = Path("data/sessions")
    jd_path: Path | None = Path("config/jd.example.yaml")
    job_description: str = ""

    # OpenAI-compatible LLM (MiniMax / OpenRouter / etc.)
    llm_base_url: str = "https://api.minimax.chat/v1"
    llm_api_key: str = ""
    llm_model: str = "MiniMax-M2.7"
    # MiniMax OpenAI 兼容接口：为 true 时在请求体带 reasoning_split，思考进 reasoning_details，content 仅正文（见 platform.minimax.io 文档）
    llm_reasoning_split: bool = True
    # 简历结构化等长 JSON 输出，避免默认 max_tokens 截断导致括号不匹配
    llm_max_tokens_resume: int = 16384
    # 面试计划（interview_plan + question_order + experience_blocks）同样可能很长；不设则走 API 默认，易被截断后出现「主问题数量不足」
    llm_max_tokens_planning: int = 16384
    # 最终报告六段式 JSON（候选人概要等）
    llm_max_tokens_report: int = 4096
    # 候选人学习建议（/api/candidates/{id}/coach_resume?task=learning）
    llm_max_tokens_candidate_learning: int = 16384
    # 候选人简历建议（/api/candidates/{id}/coach_resume?task=resume）
    llm_max_tokens_candidate_resume: int = 16384
    # 报告结束后：基于原始问答刷新候选人画像
    llm_max_tokens_profile_refresh: int = 16384
    # 候选人存储拆分（meta/profile/analysis 分文件）
    candidate_split_storage_enabled: bool = True
    # 兼容期开关：写新分文件时是否同步镜像写 legacy candidate.json
    candidate_legacy_mirror_write: bool = False

    use_fake_llm: bool = False

    personality_enabled_default: bool = True

    # Guards (override via env if needed)
    min_main_questions: int = 3
    max_total_questions: int = 12
    max_followups_per_question: int = 1
    # False：技术面严格按 interview_plan 队列逐题问，不调 LLM 做追问/提前收尾；True：恢复动态决策
    dynamic_follow_up_decision: bool = False
    # True 且未开启动态追问：提交回答后先返回下一题，评分在 asyncio 后台任务中写入 scores（下一答前会等待上一轮评完）
    defer_technical_scoring: bool = True
    max_questions_per_experience: int = 4
    # 含行为题 + 与报告（candidate_intro/专长/动机/目标/薪资等）对齐的补充问
    personality_questions_count: int = 6
    # True：WRAP 后按 JD+画像+技术面摘录 LLM 生成人格题；False：使用 prompts 内静态列表
    personality_dynamic_questions: bool = True
    llm_max_tokens_personality_plan: int = 2048
    max_retry_per_state: int = 2
    # intro 合并后画像缺口检查：最多发起几轮补问（每轮最多 2 个问题）
    max_intro_profile_clarify_cycles: int = 2

    # 终端日志：DEBUG / INFO / WARNING
    log_level: str = "INFO"

    # ---------- STT（Phase 2 语音）----------
    # 可选：ffmpeg.exe 绝对路径（Windows 终端未继承 PATH 时常用）
    ffmpeg_path: str = ""
    # fake | xfyun | local_whisper | sensevoice_http
    stt_backend: str = "sensevoice_http"
    # SenseVoice 独立服务（HTTP），见 README
    sensevoice_base_url: str = "http://127.0.0.1:50000"
    sensevoice_timeout_sec: float = 300.0
    sensevoice_upload_filename: str = "answer.webm"
    xfyun_app_id: str = ""
    xfyun_api_key: str = ""
    xfyun_api_secret: str = ""
    # 长音频：按静音 VAD 切段后多路流式听写；file 为占位（未实现 HTTP 文件转写）
    stt_long_audio_strategy: str = "vad"
    stt_use_vad_segment: bool = True
    whisper_model_size: str = "base"
    # 仅给前端 GET /api/config 提示；真正自动提交可在 app.js 再读该字段
    transcribe_auto_submit: bool = False
    tts_enabled: bool = True
    # 新题目出现时是否自动朗读（前端）；手动「朗读题目」仍可用
    tts_auto_play_question: bool = True
    # TTS: browser = Web Speech API（零依赖）；kokoro = 服务端 Kokoro-82M（需 pip install kokoro 等）
    tts_backend: str = "browser"
    tts_max_chars: int = 4000
    kokoro_voice_zh: str = "zf_xiaobei"
    kokoro_voice_en: str = "af_heart"
    kokoro_speed: float = 1.0
    # 留空为自动（CPU/CUDA/MPS）；可设 cpu / cuda / mps
    kokoro_device: str = ""
    # Hugging Face 缓存根（Kokoro 等）；对应环境变量 HF_HOME。空则 Windows 下若存在 E:\ 默认 E:\modelcache\huggingface
    hf_home: str = ""


@lru_cache
def get_settings() -> Settings:
    return Settings()
