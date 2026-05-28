from __future__ import annotations

import json
import hashlib
import re
from app.bootstrap_model_cache import apply_model_cache_env

apply_model_cache_env()

from pathlib import Path

import yaml
from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles

from app.config import get_settings
from app.schemas.scores import normalize_final_report_per_answer_scores
from app.logging_config import get_progress_logger, setup_logging
from app.services.session_runner import SessionRunner, _build_session_delta
from app.services.llm import call_llm_json
from app.services.stt.audio_pcm import AudioConvertError, FFmpegNotFoundError
from app.services.stt.factory import transcribe_audio_bytes
from app.services.stt.sensevoice_http import SenseVoiceSTTError
from app.services.tts.kokoro_backend import kokoro_available, synthesize_wav_kokoro
from app.services.tts.text import prepare_tts_text
from app.storage.candidate_store import mask_email, normalize_topic

setup_logging(get_settings().log_level)
_log = get_progress_logger()


def load_job_description() -> str:
    s = get_settings()
    if s.job_description.strip():
        return s.job_description
    if s.jd_path and Path(s.jd_path).is_file():
        raw = yaml.safe_load(Path(s.jd_path).read_text(encoding="utf-8"))
        if isinstance(raw, dict) and raw.get("job_description"):
            return str(raw["job_description"])
    return "Software / AI engineering role. Details in config/jd.example.yaml."


app = FastAPI(title="AI Interview Agent", version="0.1.0")
runner = SessionRunner()

static_dir = Path(__file__).resolve().parent.parent / "static"
if static_dir.is_dir():
    app.mount("/static", StaticFiles(directory=str(static_dir)), name="static")


@app.get("/")
async def index():
    index_path = static_dir / "index.html"
    if index_path.is_file():
        return FileResponse(index_path)
    return JSONResponse({"ok": True, "message": "Place static/index.html for UI"})


@app.post("/api/sessions")
async def create_session(
    job_description: str | None = Form(None),
    resume: UploadFile | None = File(None),
    personality_enabled: str | None = Form(None),
    locale: str | None = Form(None),
    candidate_name: str | None = Form(None),
    candidate_email: str | None = Form(None),
    reuse_candidate_snapshot: str | None = Form(None),
):
    jd = (job_description or "").strip() or load_job_description()
    pe = None
    if personality_enabled is not None:
        pe = personality_enabled.lower() in ("1", "true", "yes", "on")
    loc = locale.strip().lower() if locale else "zh"
    if loc not in ("zh", "en"):
        loc = "zh"

    cname = (candidate_name or "").strip()
    cemail = (candidate_email or "").strip()
    if (cname and not cemail) or (cemail and not cname):
        raise HTTPException(400, "candidate_name and candidate_email must be provided together")

    reuse = str(reuse_candidate_snapshot or "true").strip().lower() in ("1", "true", "yes", "on")
    candidate = None
    snapshot = None
    snapshot_resume_raw = ""
    if cname and cemail:
        candidate = runner.candidate_store.get_or_create_candidate(cname, cemail)
        if reuse:
            snapshot = candidate.get("candidate_profile_snapshot") or {}
            assets = candidate.get("resume_assets") or {}
            snapshot_resume_raw = str(assets.get("resume_raw_text", "") or "")

    ctx = await runner.create_session(
        jd,
        None,
        personality_enabled=pe,
        locale=loc,
        candidate_id=str(candidate.get("candidate_id")) if candidate else None,
        candidate_name=cname,
        candidate_email=cemail,
        reuse_candidate_snapshot=reuse,
        prefill_profile_snapshot=snapshot if isinstance(snapshot, dict) else None,
        prefill_resume_raw_text=snapshot_resume_raw,
    )
    if candidate:
        runner.candidate_store.link_session(str(candidate.get("candidate_id")), ctx.session_id)
    if resume and resume.filename:
        data = await resume.read()
        path = runner.store.save_upload(ctx.session_id, resume.filename, data)
        ctx.resume_pdf_path = str(path)
        runner.store.save_context(ctx)
        if candidate:
            runner.candidate_store.update_candidate_snapshot(
                str(candidate.get("candidate_id")),
                resume_pdf_path=str(path),
            )

    return {
        "session_id": ctx.session_id,
        "state": ctx.state,
        "candidate_id": ctx.candidate_id,
        "candidate_email_masked": mask_email(ctx.candidate_email),
    }


@app.post("/api/sessions/{session_id}/start")
async def start_session(session_id: str):
    _log.info("HTTP start_session session_id=%s", session_id)
    try:
        ctx = await runner.start_session(session_id)
    except ValueError:
        raise HTTPException(404, "session not found")
    _log.info("HTTP start_session done session_id=%s state=%s", session_id, ctx.state)
    return {"view": runner.to_public_view(ctx).model_dump(), "context": _safe_context(ctx)}


@app.post("/api/sessions/{session_id}/answer")
async def answer(session_id: str, text: str = Form(...)):
    _log.info("HTTP answer session_id=%s chars=%s", session_id, len(text or ""))
    try:
        ctx = await runner.submit_answer(session_id, text)
    except ValueError:
        raise HTTPException(404, "session not found")
    except RuntimeError as e:
        raise HTTPException(400, str(e))
    return {"view": runner.to_public_view(ctx).model_dump(), "context": _safe_context(ctx)}


@app.get("/api/config")
async def public_config():
    s = get_settings()
    return {
        "transcribe_auto_submit": s.transcribe_auto_submit,
        "tts_enabled": s.tts_enabled,
        "tts_auto_play_question": s.tts_auto_play_question,
        "tts_backend": s.tts_backend,
        "stt_backend": s.stt_backend,
    }


@app.post("/api/tts")
async def synthesize_tts(text: str = Form(...), locale: str | None = Form(None)):
    """Return WAV audio when `TTS_BACKEND=kokoro` and Kokoro is installed; else 503."""
    s = get_settings()
    if (s.tts_backend or "").strip().lower() != "kokoro":
        raise HTTPException(
            503,
            "TTS backend is not Kokoro. Set TTS_BACKEND=kokoro in .env and install optional deps.",
        )
    if not kokoro_available():
        raise HTTPException(
            503,
            "Kokoro not installed. Example: pip install kokoro 'misaki[zh]' soundfile torch",
        )
    loc = (locale or "zh").strip().lower()
    if loc not in ("zh", "en"):
        loc = "zh"
    lang_code = "z" if loc == "zh" else "a"
    voice = s.kokoro_voice_zh if loc == "zh" else s.kokoro_voice_en
    cleaned = prepare_tts_text(text, s.tts_max_chars)
    if not cleaned.strip():
        raise HTTPException(400, "text is empty after sanitization")
    try:
        wav = synthesize_wav_kokoro(
            cleaned,
            lang_code=lang_code,
            voice=voice,
            speed=float(s.kokoro_speed),
            device=s.kokoro_device or None,
        )
    except Exception as e:
        _log.exception("kokoro tts failed")
        raise HTTPException(502, f"TTS synthesis failed: {e}") from e
    return Response(content=wav, media_type="audio/wav")


def _normalize_stt_ui_locale(raw: str | None) -> str | None:
    if not raw or not str(raw).strip():
        return None
    loc = str(raw).strip().lower()
    return loc if loc in ("zh", "en") else None


async def _transcribe_session_audio(
    session_id: str, data: bytes, content_type: str | None, *, ui_locale: str | None = None
) -> dict:
    ctx = runner.store.load_context(session_id)
    if not ctx:
        raise HTTPException(404, "session not found")
    lang = _normalize_stt_ui_locale(ui_locale) or ctx.locale
    if lang not in ("zh", "en"):
        lang = "zh"
    try:
        result = await transcribe_audio_bytes(data, content_type=content_type, language=lang)
    except FFmpegNotFoundError as e:
        raise HTTPException(503, str(e)) from e
    except AudioConvertError as e:
        raise HTTPException(422, str(e)) from e
    except SenseVoiceSTTError as e:
        if e.status_code == 507:
            raise HTTPException(503, str(e)) from e
        if e.status_code == 422:
            raise HTTPException(422, str(e)) from e
        raise HTTPException(502, str(e)) from e
    except RuntimeError as e:
        raise HTTPException(502, str(e)) from e
    except Exception as e:
        _log.exception("transcribe failed session_id=%s", session_id)
        raise HTTPException(502, f"transcription failed: {e}") from e
    return {"text": result.text, "confidence": result.confidence}


@app.post("/api/sessions/{session_id}/transcribe")
async def transcribe_session(
    session_id: str,
    audio: UploadFile = File(...),
    locale: str | None = Form(None),
):
    data = await audio.read()
    return await _transcribe_session_audio(session_id, data, audio.content_type, ui_locale=locale)


@app.post("/api/audio/upload")
async def audio_upload(
    session_id: str = Form(...),
    audio: UploadFile = File(...),
    locale: str | None = Form(None),
):
    """SPEC-compatible alias for POST /api/sessions/{session_id}/transcribe."""
    data = await audio.read()
    return await _transcribe_session_audio(session_id, data, audio.content_type, ui_locale=locale)


@app.get("/api/sessions/{session_id}")
async def get_session(session_id: str):
    ctx = runner.store.load_context(session_id)
    if not ctx:
        raise HTTPException(404, "session not found")
    return {"view": runner.to_public_view(ctx).model_dump(), "context": _safe_context(ctx)}


@app.get("/api/sessions/{session_id}/report")
async def get_report(session_id: str):
    ctx = runner.store.load_context(session_id)
    if not ctx:
        raise HTTPException(404, "session not found")
    if ctx.state != "SESSION_DONE":
        raise HTTPException(400, "report not ready")
    fr = ctx.final_report or {}
    return normalize_final_report_per_answer_scores(fr) if fr else {}


def _avg(vs: list[float]) -> float:
    if not vs:
        return 0.0
    return round(sum(vs) / len(vs), 3)


def _session_history_row(session_id: str) -> dict:
    ctx = runner.store.load_context(session_id)
    if not ctx:
        return {"session_id": session_id, "missing": True}
    per_rows = (ctx.final_report or {}).get("per_answer_scores") or []
    if not per_rows and ctx.scores:
        per_rows = [s.model_dump() for s in ctx.scores]
    ex_scores: list[float] = []
    cl_scores: list[float] = []
    de_scores: list[float] = []
    for row in per_rows:
        if not isinstance(row, dict):
            continue
        try:
            ex_scores.append(float(((row.get("expertise") or {}).get("score") or 0)))
            cl_scores.append(float(((row.get("clarity") or {}).get("score") or 0)))
            de_scores.append(float(((row.get("detailedness") or {}).get("score") or 0)))
        except Exception:
            continue
    fuku = ((ctx.final_report or {}).get("fuku_report_sections") or {}) if isinstance(ctx.final_report, dict) else {}
    return {
        "session_id": ctx.session_id,
        "state": ctx.state,
        "created_at": ctx.created_at,
        "updated_at": ctx.updated_at,
        "avg_scores": {
            "expertise": _avg(ex_scores),
            "clarity": _avg(cl_scores),
            "detailedness": _avg(de_scores),
        },
        "overall_summary": str((ctx.final_report or {}).get("overall_summary", "") or "")[:600],
        "candidate_intro": str(fuku.get("candidate_introduction", "") or "")[:600],
        "report_ready": bool(ctx.state == "SESSION_DONE" and ctx.final_report),
    }


@app.get("/api/candidates")
async def list_candidates(q: str = ""):
    return {"items": runner.candidate_store.list_candidates(q=q)}


@app.get("/api/candidates/{candidate_id}")
async def get_candidate(candidate_id: str):
    rec = runner.candidate_store.get_candidate(candidate_id)
    if not rec:
        raise HTTPException(404, "candidate not found")
    sessions = rec.get("sessions") or []
    session_rows = [_session_history_row(str(sid)) for sid in sessions]
    session_rows.sort(key=lambda x: str(x.get("created_at", "")), reverse=True)
    return {
        "candidate_id": rec.get("candidate_id"),
        "name": rec.get("name", ""),
        "email_masked": rec.get("email_masked", ""),
        "status": rec.get("status", "active"),
        "candidate_profile_snapshot": rec.get("candidate_profile_snapshot") or {},
        "profile_snapshot_updated_at": rec.get("profile_snapshot_updated_at", ""),
        "candidate_library_profile": rec.get("candidate_library_profile") or {},
        "library_profile_updated_at": rec.get("library_profile_updated_at", ""),
        "tags": rec.get("tags", []),
        "notes": rec.get("notes", ""),
        "sessions": session_rows,
        "sessions_count": len(session_rows),
        "last_session_at": rec.get("last_session_at", ""),
        "updated_at": rec.get("updated_at", ""),
    }


@app.get("/api/candidates/{candidate_id}/storage_status")
async def get_candidate_storage_status(candidate_id: str):
    rec = runner.candidate_store.get_candidate(candidate_id)
    if not rec:
        raise HTTPException(404, "candidate not found")
    return runner.candidate_store.storage_status(candidate_id)


@app.post("/api/candidates/migrate_split_storage")
async def migrate_candidates_split_storage():
    return runner.candidate_store.migrate_all_candidates_to_split()


@app.post("/api/candidates/{candidate_id}/library_profile/rebuild")
async def rebuild_candidate_library_profile(
    candidate_id: str,
    session_id: str | None = Form(None),
    all_sessions: str | None = Form(None),
    clear_existing: str | None = Form(None),
):
    rec = runner.candidate_store.get_candidate(candidate_id)
    if not rec:
        raise HTTPException(404, "candidate not found")
    use_all = str(all_sessions or "false").strip().lower() in ("1", "true", "yes", "on")
    clear = str(clear_existing or "false").strip().lower() in ("1", "true", "yes", "on")
    if use_all:
        out = await runner.rebuild_candidate_library_profile_all(
            candidate_id,
            clear_existing=clear,
        )
    else:
        out = await runner.rebuild_candidate_library_profile(
            candidate_id,
            session_id=(session_id or "").strip(),
        )
    if not out.get("ok"):
        raise HTTPException(400, str(out.get("error", "rebuild failed")))
    return out


@app.get("/api/candidates/{candidate_id}/history")
async def get_candidate_history(candidate_id: str):
    rec = runner.candidate_store.get_candidate(candidate_id)
    if not rec:
        raise HTTPException(404, "candidate not found")
    rows = [_session_history_row(str(sid)) for sid in (rec.get("sessions") or [])]
    rows.sort(key=lambda x: str(x.get("created_at", "")))
    return {
        "candidate_id": rec.get("candidate_id"),
        "name": rec.get("name", ""),
        "email_masked": rec.get("email_masked", ""),
        "timeline": rows,
    }


@app.get("/api/candidates/{candidate_id}/analysis")
async def get_candidate_analysis(candidate_id: str):
    rec = runner.candidate_store.get_candidate(candidate_id)
    if not rec:
        raise HTTPException(404, "candidate not found")
    view = runner.candidate_store.get_analysis_view(candidate_id) or {}
    return {
        "candidate_id": rec.get("candidate_id"),
        "name": rec.get("name", ""),
        "email_masked": rec.get("email_masked", ""),
        "analysis": view,
    }


@app.post("/api/candidates/{candidate_id}/learning_plan/add")
async def add_candidate_learning_plan(candidate_id: str, coaching_json: str = Form(...)):
    rec = runner.candidate_store.get_candidate(candidate_id)
    if not rec:
        raise HTTPException(404, "candidate not found")
    try:
        payload = json.loads(coaching_json or "{}")
    except Exception:
        raise HTTPException(400, "invalid coaching_json")
    if not isinstance(payload, dict):
        raise HTTPException(400, "coaching_json must be an object")
    trend = ((rec.get("analysis_store") or {}).get("trend_metrics") or {})
    sid = str(trend.get("last_session_id", "") or "")
    merged = runner.candidate_store.add_learning_plan_items(candidate_id, payload, session_id=sid)
    return {"candidate_id": candidate_id, **merged}


@app.post("/api/candidates/{candidate_id}/analysis/rebuild")
async def rebuild_candidate_analysis(candidate_id: str, clear_existing: str | None = Form(None)):
    rec = runner.candidate_store.get_candidate(candidate_id)
    if not rec:
        raise HTTPException(404, "candidate not found")
    clear = str(clear_existing or "true").strip().lower() in ("1", "true", "yes", "on")
    if clear:
        runner.candidate_store.clear_analysis_store(candidate_id)
    sessions = rec.get("sessions") or []
    ok = 0
    skipped = 0
    failed: list[dict[str, str]] = []
    for sid in sessions:
        ctx = runner.store.load_context(str(sid))
        if not ctx:
            skipped += 1
            continue
        # 只纳入已完成且有评分的会话，避免把 INTRO/空会话拉低趋势到 0
        if ctx.state != "SESSION_DONE" or not ctx.scores:
            skipped += 1
            continue
        try:
            delta = _build_session_delta(ctx)
            merged = runner.candidate_store.merge_session_delta(candidate_id, delta)
            if merged is None:
                skipped += 1
            else:
                ok += 1
        except Exception as e:
            failed.append({"session_id": str(sid), "error": str(e)[:220]})
    return {
        "candidate_id": candidate_id,
        "sessions_total": len(sessions),
        "merged_ok": ok,
        "skipped": skipped,
        "failed": failed,
    }


def _advice_signature(topic: str, action: str) -> str:
    raw = normalize_topic(topic) + "|" + " ".join((action or "").strip().split()).casefold()
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]


_QREF_RE = re.compile(r"\bQ\d+\b", re.IGNORECASE)


def _sanitize_user_facing_text(text: str) -> str:
    s = str(text or "")
    s = _QREF_RE.sub("相关题目", s)
    return " ".join(s.split())


def _sanitize_coaching_payload(obj: Any) -> Any:
    if isinstance(obj, str):
        return _sanitize_user_facing_text(obj)
    if isinstance(obj, list):
        return [_sanitize_coaching_payload(x) for x in obj]
    if isinstance(obj, dict):
        return {k: _sanitize_coaching_payload(v) for k, v in obj.items()}
    return obj


def _collect_advice_candidates_from_coaching(coaching: dict[str, Any], mode: str) -> list[dict[str, str]]:
    out: list[dict[str, str]] = []
    if mode in ("learning", "all"):
        for row in coaching.get("knowledge_gaps", []) or []:
            if not isinstance(row, dict):
                continue
            topic = str(row.get("topic", "")).strip()
            reason = str(row.get("reason", "")).strip()
            if topic and reason:
                out.append({"topic": topic, "action": reason, "advice_type": "knowledge_gap"})
        for row in coaching.get("learning_plan_1w", []) or []:
            if not isinstance(row, dict):
                continue
            topic = str(row.get("task", "")).strip() or "learning_plan_1w"
            action = str(row.get("task", "")).strip()
            if action:
                out.append({"topic": topic, "action": action, "advice_type": "learning_plan_1w"})
        for row in coaching.get("learning_plan_2w", []) or []:
            if not isinstance(row, dict):
                continue
            topic = str(row.get("focus", "")).strip() or "learning_plan_2w"
            action = str(row.get("focus", "")).strip()
            if action:
                out.append({"topic": topic, "action": action, "advice_type": "learning_plan_2w"})
        for row in coaching.get("mock_interview_tasks", []) or []:
            if not isinstance(row, dict):
                continue
            topic = str(row.get("goal", "")).strip() or "mock_interview"
            action = str(row.get("question", "")).strip()
            if action:
                out.append({"topic": topic, "action": action, "advice_type": "mock_interview"})
    if mode in ("resume", "all"):
        for row in coaching.get("resume_rewrite_suggestions", []) or []:
            if not isinstance(row, dict):
                continue
            topic = str(row.get("section", "")).strip() or "resume"
            action = str(row.get("suggestion", "")).strip()
            if action:
                out.append({"topic": topic, "action": action, "advice_type": "resume_rewrite"})
    return out


def _filter_recent_reused_advice(coaching: dict[str, Any], reused_rows: list[dict[str, Any]]) -> dict[str, Any]:
    reused_signs = set()
    for row in reused_rows:
        if not isinstance(row, dict):
            continue
        if str(row.get("status", "")) != "reused_recent":
            continue
        reused_signs.add(_advice_signature(str(row.get("topic", "")), str(row.get("action", ""))))
    if not reused_signs:
        return coaching

    out = dict(coaching)
    def keep_rows(rows: list[dict[str, Any]], key_topic: str, key_action: str) -> list[dict[str, Any]]:
        kept: list[dict[str, Any]] = []
        for r in rows:
            if not isinstance(r, dict):
                continue
            sign = _advice_signature(str(r.get(key_topic, "")), str(r.get(key_action, "")))
            if sign in reused_signs:
                continue
            kept.append(r)
        return kept

    out["knowledge_gaps"] = keep_rows(list(out.get("knowledge_gaps") or []), "topic", "reason")
    out["learning_plan_1w"] = keep_rows(list(out.get("learning_plan_1w") or []), "task", "task")
    out["learning_plan_2w"] = keep_rows(list(out.get("learning_plan_2w") or []), "focus", "focus")
    out["mock_interview_tasks"] = keep_rows(list(out.get("mock_interview_tasks") or []), "goal", "question")
    out["resume_rewrite_suggestions"] = keep_rows(
        list(out.get("resume_rewrite_suggestions") or []), "section", "suggestion"
    )
    return out


@app.post("/api/candidates/{candidate_id}/coach_resume")
async def coach_candidate_resume(
    candidate_id: str,
    locale: str | None = Form(None),
    task: str | None = Form(None),  # learning | resume | all
    context_level: str | None = Form(None),  # lite | normal
):
    rec = runner.candidate_store.get_candidate(candidate_id)
    if not rec:
        raise HTTPException(404, "candidate not found")
    s = get_settings()
    loc = (locale or "zh").strip().lower()
    if loc not in ("zh", "en"):
        loc = "zh"
    profile = rec.get("candidate_profile_snapshot") or {}
    mode = (task or "all").strip().lower()
    if mode not in ("learning", "resume", "all"):
        mode = "all"
    lvl = (context_level or "lite").strip().lower()
    if lvl not in ("lite", "normal"):
        lvl = "lite"

    analysis = (rec.get("analysis_store") or {}) if isinstance(rec, dict) else {}
    weak_points = list((analysis.get("weak_points") or []))
    strength_points = list((analysis.get("strength_points") or []))
    digests = list((analysis.get("session_digests") or []))
    trend_metrics = dict((analysis.get("trend_metrics") or {}))
    if lvl == "lite":
        weak_points = weak_points[:8]
        strength_points = strength_points[:5]
        digests = digests[-4:]
    else:
        weak_points = weak_points[:16]
        strength_points = strength_points[:10]
        digests = digests[-8:]

    # 传给 coach 的上下文也做去内部题号，避免模型复述 Q1/Q4
    weak_points = _sanitize_coaching_payload(weak_points)
    strength_points = _sanitize_coaching_payload(strength_points)
    digests = _sanitize_coaching_payload(digests)

    # 没有有效增量仓数据时，不让 LLM“盲猜”薄弱点，直接返回可执行提示
    if mode in ("learning", "all") and not weak_points and not digests:
        return {
            "candidate_id": rec.get("candidate_id"),
            "name": rec.get("name", ""),
            "email_masked": rec.get("email_masked", ""),
            "task": mode,
            "context_level": lvl,
            "coaching": {
                "knowledge_gaps": [],
                "learning_plan_1w": [],
                "learning_plan_2w": [],
                "mock_interview_tasks": [],
                "note": "分析数据不足：请先完成至少 1 场已结束且有评分的面试，或执行分析重建。",
            },
            "advice_registry_result": {"new": [], "reused": []},
        }

    learning_result: dict = {}
    resume_result: dict = {}

    if mode in ("learning", "all"):
        if loc == "zh":
            learning_system = "你是技术面试学习教练。只输出合法 JSON，不要 markdown。"
            learning_user = (
                "请基于候选人的增量分析仓输出学习提升建议。避免重复过往建议。\n"
                "不要提及内部题号（如 Q1/Q2/Q3），必须使用能力主题或行为现象描述。\n"
                "输出 JSON:\n"
                "{\n"
                '  "knowledge_gaps": [{"topic":"", "reason":"", "priority":"high|medium|low"}],\n'
                '  "learning_plan_1w": [{"day":"", "task":"", "deliverable":""}],\n'
                '  "learning_plan_2w": [{"week":"", "focus":"", "deliverable":""}],\n'
                '  "mock_interview_tasks": [{"question":"", "goal":"", "rubric":""}]\n'
                "}\n\n"
                f"趋势指标：{json.dumps(trend_metrics, ensure_ascii=False)}\n\n"
                f"弱点（Top）：{json.dumps(weak_points, ensure_ascii=False)[:9000]}\n\n"
                f"近期会话摘要：{json.dumps(digests, ensure_ascii=False)[:6000]}"
            )
        else:
            learning_system = "You are a technical interview coach. Output strict JSON only."
            learning_user = (
                "Based on candidate incremental analysis store, output focused learning advice. Avoid repeating old advice.\n"
                "Do not mention internal IDs like Q1/Q2/Q3; use skill themes and observable behavior only.\n"
                "Output JSON:\n"
                "{\n"
                '  "knowledge_gaps": [{"topic":"", "reason":"", "priority":"high|medium|low"}],\n'
                '  "learning_plan_1w": [{"day":"", "task":"", "deliverable":""}],\n'
                '  "learning_plan_2w": [{"week":"", "focus":"", "deliverable":""}],\n'
                '  "mock_interview_tasks": [{"question":"", "goal":"", "rubric":""}]\n'
                "}\n\n"
                f"Trend metrics: {json.dumps(trend_metrics, ensure_ascii=False)}\n\n"
                f"Weak points (Top): {json.dumps(weak_points, ensure_ascii=False)[:9000]}\n\n"
                f"Recent session digests: {json.dumps(digests, ensure_ascii=False)[:6000]}"
            )
        learning_result = await call_llm_json(
            runner.llm,
            learning_system,
            learning_user,
            max_retries=2,
            max_tokens=s.llm_max_tokens_candidate_learning,
        )

    if mode in ("resume", "all"):
        latest_summary = digests[-1] if digests else {}
        if loc == "zh":
            resume_system = "你是简历优化顾问。只输出合法 JSON，不要 markdown。"
            resume_user = (
                "请基于候选人画像、优势/弱点摘要与最近面试反馈，给出可执行的简历改写建议。避免重复建议。\n"
                "输出 JSON:\n"
                "{\n"
                '  "resume_rewrite_suggestions": [{"section":"", "problem":"", "suggestion":"", "example":""}]\n'
                "}\n\n"
                f"候选人画像：{json.dumps(profile, ensure_ascii=False)[:7000]}\n\n"
                f"优势摘要：{json.dumps(strength_points, ensure_ascii=False)[:2800]}\n\n"
                f"弱点摘要：{json.dumps(weak_points, ensure_ascii=False)[:3500]}\n\n"
                f"最近面试反馈：{json.dumps(latest_summary, ensure_ascii=False)[:3200]}"
            )
        else:
            resume_system = "You are a resume optimization advisor. Output strict JSON only."
            resume_user = (
                "Based on candidate profile, strengths/weaknesses summary and latest interview feedback, provide actionable resume rewrites. Avoid duplicates.\n"
                "Output JSON:\n"
                "{\n"
                '  "resume_rewrite_suggestions": [{"section":"", "problem":"", "suggestion":"", "example":""}]\n'
                "}\n\n"
                f"Candidate profile: {json.dumps(profile, ensure_ascii=False)[:7000]}\n\n"
                f"Strength summary: {json.dumps(strength_points, ensure_ascii=False)[:2800]}\n\n"
                f"Weak summary: {json.dumps(weak_points, ensure_ascii=False)[:3500]}\n\n"
                f"Latest interview feedback: {json.dumps(latest_summary, ensure_ascii=False)[:3200]}"
            )
        resume_result = await call_llm_json(
            runner.llm,
            resume_system,
            resume_user,
            max_retries=2,
            max_tokens=s.llm_max_tokens_candidate_resume,
        )

    result: dict[str, Any] = {}
    result.update(learning_result or {})
    result.update(resume_result or {})
    result = _sanitize_coaching_payload(result)
    advice_candidates = _collect_advice_candidates_from_coaching(result, mode)
    advice_merge = runner.candidate_store.register_advice_candidates(
        candidate_id,
        advice_candidates,
        session_id=str((trend_metrics or {}).get("last_session_id", "")),
    )
    filtered = _filter_recent_reused_advice(result, advice_merge.get("reused") or [])

    return {
        "candidate_id": rec.get("candidate_id"),
        "name": rec.get("name", ""),
        "email_masked": rec.get("email_masked", ""),
        "task": mode,
        "context_level": lvl,
        "coaching": filtered,
        "advice_registry_result": advice_merge,
    }


def _safe_context(ctx):
    """Trim context for API (avoid huge blobs)."""
    d = ctx.model_dump()
    d.pop("resume_raw_text", None)
    if d.get("candidate_email"):
        d["candidate_email_masked"] = mask_email(str(d.get("candidate_email")))
        d["candidate_email"] = ""
    if d.get("resume_pdf_path"):
        d["resume_pdf_path"] = Path(str(d["resume_pdf_path"])).name
    return d
