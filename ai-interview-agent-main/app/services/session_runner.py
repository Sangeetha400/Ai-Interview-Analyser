from __future__ import annotations

import asyncio
import json
import re
from pathlib import Path
from typing import Any

from app.config import Settings, get_settings
from app.logging_config import get_progress_logger, setup_logging
from app.schemas.context import ChatTurn, InterviewContext, SessionPublicView, utc_now
from app.schemas.plan import InterviewPlan, PlannedQuestion
from app.schemas.scores import (
    AnswerDecision,
    DimensionScore,
    ExperienceSummaryEval,
    PerAnswerScore,
    PersonalityProfile,
    dedupe_per_answer_scores_by_question_id,
)
from app.services.fuku_report_text import format_fuku_section_value
from app.services.llm import FakeLLM, call_llm_json, extract_json_object, get_llm
from app.services.prompts import get_bundle
from app.services.resume_pdf import draft_quality_ok, extract_text_from_pdf
from app.state_machine.engine import log_transition, transition
from app.state_machine.events import Event
from app.state_machine.states import State
from app.storage.session_store import SessionStore
from app.storage.candidate_store import CandidateStore


def _per_answer_scores_for_experience_block(ctx: InterviewContext) -> list[PerAnswerScore]:
    """刚结束的经历块对应的逐题评分（含追问、同 question_id 多条），按时间顺序。"""
    plan = ctx.interview_plan
    if not plan or ctx.experience_index >= len(plan.experience_blocks):
        return list(ctx.scores[-16:])
    block = plan.experience_blocks[ctx.experience_index]
    qids = set(block.question_ids)
    if not qids:
        return list(ctx.scores[-16:])
    out = [s for s in ctx.scores if s.question_id in qids]
    return out if out else list(ctx.scores[-16:])


def _get_question(plan: InterviewPlan | None, qid: str) -> PlannedQuestion | None:
    if not plan:
        return None
    for q in plan.interview_plan:
        if q.question_id == qid:
            return q
    return None


def _settings() -> Settings:
    return get_settings()


def _skipped_experience_block_message(locale: str) -> str:
    if locale == "zh":
        return "本经历块中的题目已在先前经历块中完成，系统未重复提问。"
    return "Questions in this block were already covered in an earlier block; no additional questions were asked."


log = get_progress_logger()
_QREF_RE = re.compile(r"\bQ\d+\b", re.IGNORECASE)


def _hide_question_ref(text: str) -> str:
    return _QREF_RE.sub("related question", str(text or ""))


def _pb(ctx: InterviewContext):
    """Shorthand to get the prompt bundle for ctx.locale."""
    return get_bundle(ctx.locale)


_ZH_RESUME_SYS = (
    "你是招聘助理。将简历纯文本结构化为一个 JSON 对象。"
    "键名必须用英文双引号；字符串用双引号；布尔用 true/false；不要用单引号、不要尾随逗号、不要注释或 markdown。"
    "字段可含 education、experience（数组）、skills、projects 等。"
)
_ZH_RESUME_USER_TAIL = (
    "只输出一个 JSON 对象，不要其他文字。education/experience 等条目精炼、避免重复粘贴全文。\n"
)
_EN_RESUME_SYS = (
    "You are a recruiting assistant. Convert resume plain text into a JSON object. "
    "Use double quotes for all keys and strings; booleans in true/false; no single quotes, trailing commas, comments, or markdown. "
    "Fields may include education, experience (array), skills, projects, etc."
)
_EN_RESUME_USER_TAIL = (
    "Output a single JSON object, no other text. Keep education/experience entries concise — avoid pasting full paragraphs.\n"
)


def _zh_summary_inject() -> str:
    return "请用中文写一段总体评价与是否建议进入下一轮（非法律承诺）。\n"


def _en_summary_inject() -> str:
    return "Write one paragraph in English as an overall evaluation and whether the candidate should proceed to the next round (not a legal commitment).\n"


FUKU_REPORT_KEYS = (
    "candidate_introduction",
    "area_of_expertise",
    "reason_to_move",
    "career_goals",
    "salary_expectations",
    "personality_assessment",
)


def _normalize_fuku_report_sections(data: dict[str, Any]) -> dict[str, str]:
    """LLM 可能把某段写成嵌套 JSON；统一格式化为可读正文。"""
    return {k: format_fuku_section_value(data.get(k)).strip() for k in FUKU_REPORT_KEYS}


def _fallback_fuku_report_sections(ctx: InterviewContext) -> dict[str, str]:
    p = ctx.candidate_profile if isinstance(ctx.candidate_profile, dict) else {}
    is_zh = ctx.locale == "zh"

    def pick_str(*keys: str) -> str:
        for k in keys:
            v = p.get(k)
            if v is None:
                continue
            if isinstance(v, (list, dict)):
                s = json.dumps(v, ensure_ascii=False)
            else:
                s = str(v)
            s = s.strip()
            if s:
                return s
        return ""

    edu = pick_str("education")
    exp = pick_str("experience")
    name = pick_str("name")
    bits = [x for x in (name, edu, exp) if x]
    if is_zh:
        candidate_intro = " ".join(bits)[:4000] if bits else "面试材料中未明确提及完整候选人背景。"
    else:
        candidate_intro = " ".join(bits)[:4000] if bits else "Full candidate background not explicitly stated in the interview materials."

    skills = p.get("skills")
    if isinstance(skills, list) and skills:
        if is_zh:
            area = "、".join(str(x) for x in skills[:32])
        else:
            area = ", ".join(str(x) for x in skills[:32])
    else:
        area = pick_str("skills", "projects") or (
            "面试材料中未明确提及擅长领域。" if is_zh else "Areas of expertise not explicitly stated in the interview materials."
        )
    if is_zh:
        goals = pick_str("career_goals", "career_goal") or "未明确提及。"
        salary = pick_str("salary_expectation", "salary_expectations", "expected_salary") or "未明确提及。"
        reason = pick_str("reason_to_move", "why_move", "job_search_reason") or (
            "未明确提及；若画像中有求职方向，可理解为寻求与目标更匹配的机会（推断）。"
        )
        pers_parts = []
        pr = ctx.personality_profile
        if pr:
            for label, dim in (
                ("稳定性", pr.stability),
                ("思维", pr.thinking),
                ("社交", pr.social),
                ("角色", pr.role),
                ("创新", pr.innovation),
            ):
                if dim:
                    pers_parts.append(f"{label}倾向{dim.leaning}：{dim.rationale or '见问卷'}")
        pers_text = "；".join(pers_parts) if pers_parts else "未完成人格评估或材料不足。"
    else:
        goals = pick_str("career_goals", "career_goal") or "Not explicitly stated."
        salary = pick_str("salary_expectation", "salary_expectations", "expected_salary") or "Not explicitly stated."
        reason = pick_str("reason_to_move", "why_move", "job_search_reason") or (
            "Not explicitly stated; if the profile contains a career direction, it may be inferred as seeking a better-matched opportunity."
        )
        pers_parts = []
        pr = ctx.personality_profile
        if pr:
            for label, dim in (
                ("Stability", pr.stability),
                ("Thinking", pr.thinking),
                ("Social", pr.social),
                ("Role", pr.role),
                ("Innovation", pr.innovation),
            ):
                if dim:
                    pers_parts.append(f"{label} leaning {dim.leaning}: {dim.rationale or 'see questionnaire'}")
        pers_text = "; ".join(pers_parts) if pers_parts else "Personality assessment not completed or materials insufficient."

    return _normalize_fuku_report_sections(
        {
            "candidate_introduction": candidate_intro,
            "area_of_expertise": area[:3000],
            "reason_to_move": reason[:2000],
            "career_goals": goals[:2000],
            "salary_expectations": salary[:1500],
            "personality_assessment": pers_text[:3500],
        }
    )


def _technical_chat_digest_for_personality(ctx: InterviewContext, max_chars: int = 4500) -> str:
    lines: list[str] = []
    for t in ctx.chat_history:
        meta = t.meta or {}
        if meta.get("technical"):
            lines.append(f"{t.role}: {t.content[:600]}")
    if not lines:
        for t in ctx.chat_history[-28:]:
            lines.append(f"{t.role}: {t.content[:400]}")
    return "\n".join(lines)[:max_chars]


def _raw_qa_evidence_for_profile_refresh(ctx: InterviewContext, max_chars: int = 14000) -> str:
    """抽取原始问答（assistant 问题 + user 回答）作为画像刷新证据，不使用总结文本。"""
    rows: list[str] = []
    pending_q: str = ""
    pending_meta: dict[str, Any] = {}
    for t in ctx.chat_history:
        meta = t.meta or {}
        if t.role == "assistant":
            pending_q = str(t.content or "").strip()
            pending_meta = meta if isinstance(meta, dict) else {}
            continue
        if t.role != "user" or not pending_q:
            continue
        phase = str(pending_meta.get("phase", "") or "")
        qid = str(pending_meta.get("qid", "") or "")
        tag = phase or ("technical" if qid else "general")
        q = pending_q.replace("\n", " ").strip()
        a = str(t.content or "").replace("\n", " ").strip()
        if q and a:
            rows.append(f"[{tag}] Q: {q}\nA: {a}")
        pending_q = ""
        pending_meta = {}
    if not rows:
        return ""
    text = "\n\n".join(rows[-36:])
    return text[:max_chars]


def personality_profile_has_scales(p: PersonalityProfile | None) -> bool:
    """是否具备可绘制五维量表条的 pole_a / pole_b 数据。"""
    if p is None:
        return False
    for key in ("stability", "thinking", "social", "role", "innovation"):
        dim = getattr(p, key, None)
        if dim is not None and str(dim.pole_a or "").strip() and str(dim.pole_b or "").strip():
            return True
    return False


def _avg_scores_for_delta(scores: list[PerAnswerScore]) -> dict[str, float]:
    if not scores:
        return {"expertise": 0.0, "clarity": 0.0, "detailedness": 0.0}
    n = float(len(scores))
    return {
        "expertise": round(sum(float(s.expertise.score) for s in scores) / n, 3),
        "clarity": round(sum(float(s.clarity.score) for s in scores) / n, 3),
        "detailedness": round(sum(float(s.detailedness.score) for s in scores) / n, 3),
    }


def _build_session_delta(ctx: InterviewContext) -> dict[str, Any]:
    weak_points: list[dict[str, Any]] = []
    strength_points: list[dict[str, Any]] = []
    for s in ctx.scores:
        qid = s.question_id or "unknown"
        pq = _get_question(ctx.interview_plan, qid)
        q_theme = ""
        if pq:
            q_theme = (pq.ability_dimension or "").strip() or (pq.main_question or "").strip()[:60]
        q_theme = q_theme or "technical question"
        # 低分维度 -> 弱点
        for dim_key, dim in (
            ("expertise", s.expertise),
            ("clarity", s.clarity),
            ("detailedness", s.detailedness),
        ):
            if int(dim.score) <= 2:
                weak_points.append(
                    {
                        "topic": f"{dim_key} in {q_theme}",
                        "severity": 3,
                        "evidence": _hide_question_ref(dim.rationale or "")[:220],
                    }
                )
            elif int(dim.score) >= 4:
                strength_points.append(
                    {
                        "topic": f"{dim_key} in {q_theme}",
                        "severity": 2,
                        "evidence": _hide_question_ref(dim.rationale or "")[:220],
                    }
                )
        for tip in (s.improvement_suggestions or [])[:4]:
            t = _hide_question_ref(str(tip).strip())
            if t:
                weak_points.append({"topic": t[:120], "severity": 3, "evidence": t[:220]})

    summary = ""
    if isinstance(ctx.final_report, dict):
        summary = str(ctx.final_report.get("overall_summary", "") or "")[:500]
    return {
        "session_id": ctx.session_id,
        "created_at": ctx.created_at,
        "scores_count": len(ctx.scores),
        "avg_scores": _avg_scores_for_delta(ctx.scores),
        "weak_points": weak_points[:40],
        "strength_points": strength_points[:30],
        "session_digest": {
            "summary": summary,
        },
    }


class SessionRunner:
    def __init__(
        self,
        store: SessionStore | None = None,
        candidate_store: CandidateStore | None = None,
    ) -> None:
        if not log.handlers:
            setup_logging(get_settings().log_level)
        self.store = store or SessionStore()
        base_candidates = self.store.base.parent / "candidates"
        self.candidate_store = candidate_store or CandidateStore(Path(base_candidates))
        self.llm = get_llm()
        self._ctx_save_locks: dict[str, asyncio.Lock] = {}
        self._answer_submit_locks: dict[str, asyncio.Lock] = {}
        self._pending_technical_score_task: dict[str, asyncio.Task[None]] = {}

    def _save(self, ctx: InterviewContext) -> None:
        ctx.touch()
        self.store.save_context(ctx)

    @staticmethod
    def _merge_missing_scores(from_disk: InterviewContext, into: InterviewContext) -> None:
        """后台评分可能先于主线程下一状态落盘；保存前把磁盘上多出的 scores 并入内存 ctx。"""
        seen = {(s.question_id, s.question_text) for s in into.scores}
        for s in from_disk.scores:
            k = (s.question_id, s.question_text)
            if k not in seen:
                into.scores.append(s)
                seen.add(k)

    @staticmethod
    def _merge_report_ctx_after_load(disk: InterviewContext, mem: InterviewContext) -> InterviewContext:
        """报告构建：磁盘含后台技术评分等；内存可能含尚未落盘的最后一轮人格问答与人格模型结果。"""
        out = disk.model_copy(deep=True)
        if len(mem.personality_answers) > len(out.personality_answers):
            out.personality_answers = list(mem.personality_answers)
        if mem.personality_profile is not None:
            out.personality_profile = mem.personality_profile
        return out

    async def _save_locked(self, ctx: InterviewContext) -> None:
        lock = self._ctx_save_locks.setdefault(ctx.session_id, asyncio.Lock())
        async with lock:
            disk = self.store.load_context(ctx.session_id)
            if disk is not None:
                self._merge_missing_scores(disk, ctx)
            self._save(ctx)

    async def _await_pending_technical_score(self, session_id: str) -> None:
        t = self._pending_technical_score_task.pop(session_id, None)
        if t is None:
            return
        try:
            await t
        except Exception:
            log.exception("后台技术题评分任务异常 session_id=%s", session_id)

    async def _technical_score_and_persist(
        self,
        session_id: str,
        question_id: str | None,
        question_text: str,
        answer: str,
    ) -> None:
        qid = question_id or "unknown"
        ctx = self.store.load_context(session_id)
        if not ctx:
            return
        try:
            score_dict = await call_llm_json(
                self.llm,
                _pb(ctx).SCORING_SYSTEM,
                _pb(ctx).score_user(question_text, answer),
            )
            pa = PerAnswerScore(
                question_id=qid,
                question_text=question_text,
                expertise=DimensionScore(**score_dict["expertise"]),
                clarity=DimensionScore(**score_dict["clarity"]),
                detailedness=DimensionScore(**score_dict["detailedness"]),
                improvement_suggestions=score_dict.get("improvement_suggestions", []),
                reference_answer=score_dict.get("reference_answer", ""),
            )
        except Exception:
            pa = PerAnswerScore(
                question_id=qid,
                question_text=question_text,
                expertise=DimensionScore(score=3, label="Average", rationale="fallback"),
                clarity=DimensionScore(score=3, label="Average", rationale="fallback"),
                detailedness=DimensionScore(score=3, label="Average", rationale="fallback"),
                improvement_suggestions=[],
                reference_answer="",
            )
        lock = self._ctx_save_locks.setdefault(session_id, asyncio.Lock())
        async with lock:
            ctx = self.store.load_context(session_id)
            if not ctx or ctx.state in (State.SESSION_DONE, State.SESSION_ABORTED):
                return
            ctx.scores.append(pa)
            self._save(ctx)

    def _schedule_technical_score_task(
        self,
        session_id: str,
        question_id: str | None,
        question_text: str,
        answer: str,
    ) -> None:
        self._pending_technical_score_task[session_id] = asyncio.create_task(
            self._technical_score_and_persist(session_id, question_id, question_text, answer),
            name=f"technical-score-{session_id}",
        )

    def _abort(self, ctx: InterviewContext, reason: str) -> None:
        ctx.last_error = reason
        transition(ctx, self.store, State.SESSION_ABORTED, Event.EV_RETRY_EXCEEDED, reason=reason)
        self._save(ctx)

    async def create_session(
        self,
        job_description: str,
        resume_pdf_path: str | None = None,
        personality_enabled: bool | None = None,
        locale: str = "zh",
        candidate_id: str | None = None,
        candidate_name: str = "",
        candidate_email: str = "",
        reuse_candidate_snapshot: bool = False,
        prefill_profile_snapshot: dict[str, Any] | None = None,
        prefill_resume_raw_text: str = "",
    ) -> InterviewContext:
        s = _settings()
        ctx = InterviewContext(
            state=State.SESSION_INIT,
            job_description=job_description or s.job_description,
            resume_pdf_path=resume_pdf_path,
            personality_enabled=s.personality_enabled_default if personality_enabled is None else personality_enabled,
            locale=locale,
            candidate_id=candidate_id,
            candidate_name=(candidate_name or "").strip(),
            candidate_email=(candidate_email or "").strip(),
            reuse_candidate_snapshot=bool(reuse_candidate_snapshot),
        )
        if reuse_candidate_snapshot and isinstance(prefill_profile_snapshot, dict) and prefill_profile_snapshot:
            ctx.candidate_profile_draft = prefill_profile_snapshot
            ctx.resume_raw_text = (prefill_resume_raw_text or "").strip()
        await self._save_locked(ctx)
        log.info("session created id=%s", ctx.session_id)
        return ctx

    async def start_session(self, session_id: str) -> InterviewContext:
        ctx = self.store.load_context(session_id)
        if not ctx:
            raise ValueError("session not found")
        if ctx.state in (State.SESSION_DONE, State.SESSION_ABORTED):
            log.info("start_session skip (terminal) id=%s state=%s", session_id, ctx.state)
            return ctx
        # 已开始过引导/答题则不再冷启动；卡在 RESUME_PDF_PARSE 时允许重试（上次请求超时或 LLM 失败未落盘后续状态）
        if ctx.state not in (State.SESSION_INIT, State.RESUME_PDF_PARSE):
            log.info("start_session skip (already past cold start) id=%s state=%s", session_id, ctx.state)
            return ctx

        if ctx.state == State.SESSION_INIT:
            log.info("→ RESUME_PDF_PARSE id=%s", session_id)
            transition(ctx, self.store, State.RESUME_PDF_PARSE, Event.EV_SESSION_START, "start pipeline")
            await self._save_locked(ctx)

        try:
            raw = ""
            if (
                ctx.reuse_candidate_snapshot
                and not ctx.resume_pdf_path
                and isinstance(ctx.candidate_profile_draft, dict)
                and bool(ctx.candidate_profile_draft)
            ):
                raw = (ctx.resume_raw_text or "").strip()
                log.info("复用候选人快照，跳过简历重解析 id=%s", session_id)
            elif ctx.resume_pdf_path:
                from pathlib import Path

                p = Path(ctx.resume_pdf_path)
                if p.is_file():
                    log.info("PDF 抽取中 id=%s file=%s", session_id, p.name)
                    raw = extract_text_from_pdf(p)
                    log.info("PDF 抽取完成 id=%s chars=%s", session_id, len(raw))
                else:
                    log.warning("PDF 路径无效 id=%s path=%s", session_id, ctx.resume_pdf_path)
            else:
                log.info("无 PDF，跳过抽取 id=%s", session_id)
            ctx.resume_raw_text = raw
            if ctx.reuse_candidate_snapshot and ctx.candidate_profile_draft:
                log.info("使用预填候选人画像初稿 id=%s", session_id)
            elif not draft_quality_ok(raw):
                log.info("简历文本过短，使用空初稿占位 id=%s", session_id)
                ctx.candidate_profile_draft = {
                    "education": "",
                    "experience": [],
                    "note": "简历文本过短或未上传，将在引导环节补充。",
                }
            else:
                log.info("LLM 结构化简历初稿… id=%s（可能较慢）", session_id)
                ctx.candidate_profile_draft = await self._llm_resume_structure(ctx, raw)
                log.info("简历初稿 JSON 就绪 id=%s keys=%s", session_id, list(ctx.candidate_profile_draft.keys())[:12])

            log.info("→ PROFILE_DRAFT_REVIEW id=%s", session_id)
            transition(ctx, self.store, State.PROFILE_DRAFT_REVIEW, Event.EV_RESUME_PARSED, "draft ready")
            await self._save_locked(ctx)

            if not self._draft_min_ok(ctx):
                log.error("初稿校验失败 id=%s", session_id)
                self._abort(ctx, "简历初稿缺少教育或经历信息，请重新上传或手动补充。")
                return ctx

            # 面试计划在引导结束并合并完整画像后再生成（见 _plan_experience_interview）
            log.info("→ INTRO_COLLECT id=%s（规划延后到 intro 合并画像后）", session_id)
            transition(ctx, self.store, State.INTRO_COLLECT, Event.EV_PROFILE_COMPLETE, "intro before planning")
            ctx.intro_question_index = 0
            ctx.current_question_text = _pb(ctx).INTRO_QUESTIONS[0]
            await self._save_locked(ctx)
            log.info("冷启动完成，等待候选人回答引导题 id=%s", session_id)
            return ctx

        except Exception as e:
            log.exception("start_session 失败 id=%s: %s", session_id, e)
            self._abort(ctx, str(e))
            return ctx

    def _draft_min_ok(self, ctx: InterviewContext) -> bool:
        d = ctx.candidate_profile_draft
        edu = d.get("education") if isinstance(d, dict) else None
        exp = d.get("experience") if isinstance(d, dict) else None
        if edu and str(edu).strip():
            return True
        if isinstance(exp, list) and len(exp) > 0:
            return True
        return False

    async def _llm_resume_structure(self, ctx: InterviewContext, raw: str) -> dict[str, Any]:
        if ctx.locale == "zh":
            sys = _ZH_RESUME_SYS
            user_tail = _ZH_RESUME_USER_TAIL
        else:
            sys = _EN_RESUME_SYS
            user_tail = _EN_RESUME_USER_TAIL
        user = f"Resume text:\n{raw[:12000]}\n\n{user_tail}"
        return await call_llm_json(
            self.llm,
            sys,
            user,
            max_retries=3,
            max_tokens=_settings().llm_max_tokens_resume,
        )

    async def submit_answer(self, session_id: str, text: str) -> InterviewContext:
        """同一 session 串行处理，避免双点发送/并发请求用旧 ctx 覆盖刚写入的人格回答。"""
        lock = self._answer_submit_locks.setdefault(session_id, asyncio.Lock())
        async with lock:
            return await self._submit_answer_inner(session_id, text)

    async def _submit_answer_inner(self, session_id: str, text: str) -> InterviewContext:
        ctx = self.store.load_context(session_id)
        if not ctx:
            raise ValueError("session not found")
        if ctx.state in (State.SESSION_DONE, State.SESSION_ABORTED):
            raise RuntimeError(
                "session already finished; answer was not saved. "
                "If you just submitted, avoid double-clicking Send or wait for the previous request to finish."
            )

        text = text.strip()
        log.info("answer id=%s state=%s chars=%s", session_id, ctx.state, len(text))
        if ctx.state in (State.ANSWER_WAIT, State.PERSONALITY_ASK) and not text:
            raise RuntimeError("answer text is empty after trim; not saved")

        if ctx.state == State.INTRO_COLLECT:
            return await self._handle_intro(ctx, text)
        if ctx.state == State.PERSONALITY_ASK:
            return await self._handle_personality_answer(ctx, text)
        if ctx.state == State.ANSWER_WAIT:
            return await self._handle_technical_answer(ctx, text)

        raise RuntimeError(f"unexpected state for answer: {ctx.state}")

    async def _handle_intro(self, ctx: InterviewContext, text: str) -> InterviewContext:
        ctx.intro_turns.append(ChatTurn(role="user", content=text))
        meta_phase = "intro_clarify" if ctx.intro_phase == "clarify" else "intro"
        ctx.chat_history.append(ChatTurn(role="user", content=text, meta={"phase": meta_phase}))

        if ctx.intro_phase == "clarify":
            ctx.intro_clarify_index += 1
            if ctx.intro_clarify_index < len(ctx.intro_clarify_queue):
                ctx.current_question_text = ctx.intro_clarify_queue[ctx.intro_clarify_index]
                ctx.chat_history.append(
                    ChatTurn(
                        role="assistant",
                        content=ctx.current_question_text,
                        meta={"phase": "intro_clarify"},
                    )
                )
                await self._save_locked(ctx)
                return ctx
            ctx.intro_phase = "scripted"
            ctx.intro_clarify_queue = []
            ctx.intro_clarify_index = 0
            try:
                return await self._run_intro_merge_and_profile_review(ctx)
            except Exception as e:
                self._abort(ctx, str(e))
                return ctx

        ctx.intro_question_index += 1
        if ctx.intro_question_index < len(_pb(ctx).INTRO_QUESTIONS):
            ctx.current_question_text = _pb(ctx).INTRO_QUESTIONS[ctx.intro_question_index]
            await self._save_locked(ctx)
            return ctx

        try:
            return await self._run_intro_merge_and_profile_review(ctx)
        except Exception as e:
            self._abort(ctx, str(e))
            return ctx

    async def _run_intro_merge_and_profile_review(self, ctx: InterviewContext) -> InterviewContext:
        """固定引导题或补问答完后：合并画像 → LLM 缺口检查 → 补问或进入技术题。"""
        intro_dialog = "\n".join(f"{t.role}: {t.content}" for t in ctx.intro_turns)
        old = ctx.state
        ctx.state = State.INTRO_MERGE
        log_transition(ctx, self.store, old, "intro_merge_start", State.INTRO_MERGE, "merge+gap")

        merged = await call_llm_json(
            self.llm,
            _pb(ctx).INTRO_MERGE_SYSTEM,
            _pb(ctx).intro_merge_user(
                json.dumps(ctx.candidate_profile_draft, ensure_ascii=False),
                intro_dialog,
            ),
        )
        ctx.candidate_profile = merged
        if ctx.candidate_id:
            self.candidate_store.update_candidate_snapshot(
                ctx.candidate_id,
                candidate_profile_snapshot=ctx.candidate_profile,
                resume_raw_text=ctx.resume_raw_text,
                resume_pdf_path=ctx.resume_pdf_path,
            )
        log.info("intro merge 完成 id=%s", ctx.session_id)

        try:
            gap_raw = await call_llm_json(
                self.llm,
                _pb(ctx).PROFILE_GAP_SYSTEM,
                _pb(ctx).profile_gap_user(
                    json.dumps(merged, ensure_ascii=False),
                    ctx.job_description,
                    intro_dialog,
                ),
            )
        except Exception as e:
            log.warning("画像缺口检查失败，跳过补问 id=%s err=%s", ctx.session_id, e)
            gap_raw = {"profile_ready": True, "clarifying_questions": []}

        ready = bool(gap_raw.get("profile_ready", True))
        missing = gap_raw.get("missing_or_uncertain") or []
        if isinstance(missing, list):
            ctx.profile_missing_fields = [str(x) for x in missing]
        questions = gap_raw.get("clarifying_questions") or []
        if not isinstance(questions, list):
            questions = []

        cycles = int(ctx.flags.get("intro_clarify_cycles", 0) or 0)
        s = _settings()
        if (not ready) and questions and cycles < s.max_intro_profile_clarify_cycles:
            ctx.flags["intro_clarify_cycles"] = cycles + 1
            ctx.intro_phase = "clarify"
            ctx.intro_clarify_queue = [str(q) for q in questions[:2]]
            ctx.intro_clarify_index = 0
            transition(ctx, self.store, State.INTRO_COLLECT, Event.EV_PROFILE_COMPLETE, "profile_clarify")
            ctx.current_question_text = ctx.intro_clarify_queue[0]
            ctx.chat_history.append(
                ChatTurn(
                    role="assistant",
                    content=ctx.current_question_text,
                    meta={"phase": "intro_clarify"},
                )
            )
            log.info(
                "画像需补问 id=%s round=%s n=%s",
                ctx.session_id,
                ctx.flags["intro_clarify_cycles"],
                len(ctx.intro_clarify_queue),
            )
            await self._save_locked(ctx)
            return ctx

        return await self._enter_technical_interview_after_intro(ctx)

    async def _plan_experience_interview(self, ctx: InterviewContext) -> None:
        """Intro 已合并 candidate_profile 后，基于 JD + 完整画像生成经历技术题计划。"""
        log.info("→ PLANNING（基于合并画像）id=%s", ctx.session_id)
        transition(ctx, self.store, State.PLANNING, Event.EV_PLAN_READY, "planning after intro merge")
        await self._save_locked(ctx)

        profile_json = json.dumps(ctx.candidate_profile, ensure_ascii=False)
        plan_dict = await call_llm_json(
            self.llm,
            _pb(ctx).PLANNING_SYSTEM,
            _pb(ctx).planning_user(ctx.job_description, profile_json),
            max_tokens=_settings().llm_max_tokens_planning,
        )
        ctx.interview_plan = InterviewPlan.model_validate(plan_dict)
        log.info(
            "规划完成 id=%s main_q=%s blocks=%s",
            ctx.session_id,
            len(ctx.interview_plan.question_order),
            len(ctx.interview_plan.experience_blocks),
        )
        if len(ctx.interview_plan.question_order) < _settings().min_main_questions:
            raise ValueError("规划主问题数量不足")
        if not ctx.interview_plan.experience_blocks:
            raise ValueError("规划缺少 experience_blocks")

    async def _enter_technical_interview_after_intro(self, ctx: InterviewContext) -> InterviewContext:
        try:
            await self._plan_experience_interview(ctx)
        except Exception as e:
            self._abort(ctx, str(e))
            return ctx

        transition(ctx, self.store, State.EXPERIENCE_PREP, Event.EV_PROFILE_COMPLETE, "merged_ready")
        self._prepare_experience_block(ctx)
        if not ctx.experience_question_queue:
            log.warning("规划经历块在去重后无题可问 id=%s", ctx.session_id)
            return await self._goto_wrap_check(ctx, "no_questions_after_plan_dedupe")
        transition(ctx, self.store, State.QUESTION_ASK, Event.EV_EXPERIENCE_READY, "first technical question")
        self._emit_technical_question(ctx)
        transition(ctx, self.store, State.ANSWER_WAIT, Event.EV_ANSWER_RECEIVED, "wait first technical")
        await self._save_locked(ctx)
        log.info("进入技术面试 id=%s", ctx.session_id)
        return ctx

    def _prepare_experience_block(self, ctx: InterviewContext) -> None:
        """按当前 experience_index 准备队列；跳过已在 ctx.scores 中出现过的 question_id（避免规划把同一 Q 放进多块导致重复出题）。"""
        assert ctx.interview_plan
        blocks = ctx.interview_plan.experience_blocks
        scored_qids = {s.question_id for s in ctx.scores if s.question_id}
        while ctx.experience_index < len(blocks):
            b = blocks[ctx.experience_index]
            ctx.current_experience_id = b.experience_id
            raw = list(b.question_ids)
            filtered = [qid for qid in raw if qid not in scored_qids]
            ctx.follow_up_count_for_question = 0
            ctx.is_follow_up = False
            if filtered:
                ctx.experience_question_queue = filtered
                if len(filtered) < len(raw):
                    log.info(
                        "prep experience block id=%s exp=%s queue=%s (dropped already-scored from %s)",
                        ctx.session_id,
                        b.experience_id,
                        filtered,
                        raw,
                    )
                return
            log.info(
                "skip experience block (all question_ids already scored) id=%s exp=%s raw=%s",
                ctx.session_id,
                b.experience_id,
                raw,
            )
            ctx.experience_evaluations.append(
                ExperienceSummaryEval(
                    experience_id=b.experience_id,
                    summary_score={},
                    strengths=[_skipped_experience_block_message(ctx.locale)],
                    gaps=[],
                    next_experience_focus="",
                )
            )
            ctx.experience_index += 1
        ctx.experience_question_queue = []

    def _emit_technical_question(self, ctx: InterviewContext) -> None:
        assert ctx.interview_plan
        if not ctx.experience_question_queue:
            return
        qid = ctx.experience_question_queue[0]
        pq = _get_question(ctx.interview_plan, qid)
        if not pq:
            ctx.current_question_text = f"(题目缺失 {qid})"
            ctx.current_question_id = qid
            return
        if ctx.is_follow_up and ctx.flags.get("pending_follow_up_text"):
            ctx.current_question_text = str(ctx.flags["pending_follow_up_text"])
        else:
            ctx.current_question_text = pq.main_question
        ctx.current_question_id = qid
        ctx.chat_history.append(
            ChatTurn(role="assistant", content=ctx.current_question_text, meta={"qid": qid, "technical": True})
        )
        ctx.total_questions_asked += 1

    async def _handle_technical_answer(self, ctx: InterviewContext, text: str) -> InterviewContext:
        await self._await_pending_technical_score(ctx.session_id)
        loaded = self.store.load_context(ctx.session_id)
        if loaded is not None:
            ctx = loaded

        ctx.chat_history.append(ChatTurn(role="user", content=text, meta={"qid": ctx.current_question_id}))
        old_state = ctx.state
        ctx.state = State.ANSWER_EVAL
        log_transition(ctx, self.store, old_state, Event.EV_ANSWER_RECEIVED, State.ANSWER_EVAL, "eval")

        s = _settings()
        use_defer = s.defer_technical_scoring and not s.dynamic_follow_up_decision

        if use_defer:
            prev_qid = ctx.current_question_id
            prev_qtext = ctx.current_question_text
            decision = AnswerDecision(decision="next_question", reason="defer_technical_background_score")
            ctx.decisions.append(decision)
            ctx.state = State.QUESTION_ADVANCE
            log_transition(
                ctx,
                self.store,
                State.ANSWER_EVAL,
                Event.EV_EVAL_READY,
                State.QUESTION_ADVANCE,
                decision.decision,
            )
            # 关键：先落盘当前回答与 chat_history，避免后续 defer 评分线程先写磁盘，
            # 导致 _run_experience_eval_and_advance() 读回旧上下文覆盖本次回答。
            await self._save_locked(ctx)
            # 先于推进状态入队，以便收尾/经历评估/报告前的 await 能等到本题评分落盘
            self._schedule_technical_score_task(ctx.session_id, prev_qid, prev_qtext, text)
            return await self._advance_after_decision(ctx, decision)

        try:
            score_dict = await call_llm_json(
                self.llm,
                _pb(ctx).SCORING_SYSTEM,
                _pb(ctx).score_user(ctx.current_question_text, text),
            )
            pa = PerAnswerScore(
                question_id=ctx.current_question_id or "unknown",
                question_text=ctx.current_question_text,
                expertise=DimensionScore(**score_dict["expertise"]),
                clarity=DimensionScore(**score_dict["clarity"]),
                detailedness=DimensionScore(**score_dict["detailedness"]),
                improvement_suggestions=score_dict.get("improvement_suggestions", []),
                reference_answer=score_dict.get("reference_answer", ""),
            )
        except Exception:
            pa = PerAnswerScore(
                question_id=ctx.current_question_id or "unknown",
                question_text=ctx.current_question_text,
                expertise=DimensionScore(score=3, label="Average", rationale="fallback"),
                clarity=DimensionScore(score=3, label="Average", rationale="fallback"),
                detailedness=DimensionScore(score=3, label="Average", rationale="fallback"),
                improvement_suggestions=[],
                reference_answer="",
            )
        ctx.scores.append(pa)

        if s.dynamic_follow_up_decision:
            pq_dec = _get_question(ctx.interview_plan, ctx.current_question_id or "")
            main_anchor = pq_dec.main_question if pq_dec else ctx.current_question_text
            directions = list(pq_dec.follow_up_directions) if pq_dec else []
            try:
                dec_raw = await call_llm_json(
                    self.llm,
                    _pb(ctx).DECISION_SYSTEM,
                    _pb(ctx).decision_user(
                        main_anchor,
                        ctx.current_question_text,
                        text,
                        directions,
                        ctx.follow_up_count_for_question,
                        s.max_followups_per_question,
                    ),
                )
                decision = AnswerDecision.model_validate(dec_raw)
            except Exception:
                decision = AnswerDecision(decision="next_question", reason="fallback")
        else:
            decision = AnswerDecision(decision="next_question", reason="plan_only_no_llm_decision")
        ctx.decisions.append(decision)

        ctx.state = State.QUESTION_ADVANCE
        log_transition(ctx, self.store, State.ANSWER_EVAL, Event.EV_EVAL_READY, State.QUESTION_ADVANCE, decision.decision)
        return await self._advance_after_decision(ctx, decision)

    async def _advance_after_decision(self, ctx: InterviewContext, decision: AnswerDecision) -> InterviewContext:
        s = _settings()
        if ctx.total_questions_asked >= s.max_total_questions:
            return await self._goto_wrap_check(ctx, "max_total_questions")

        if decision.decision == "wrap_up":
            return await self._goto_wrap_check(ctx, "model_wrap_up")

        if decision.decision == "follow_up" and ctx.follow_up_count_for_question < s.max_followups_per_question:
            ctx.follow_up_count_for_question += 1
            ctx.is_follow_up = True
            pq_fu = _get_question(ctx.interview_plan, ctx.current_question_id or "")
            plan_dirs = list(pq_fu.follow_up_directions) if pq_fu else []
            fq = (decision.follow_up_question or "").strip()
            if not fq and plan_dirs:
                fq = f"请结合刚才的回答，具体说说「{plan_dirs[0]}」这部分你是怎么做的？"
            ctx.flags["pending_follow_up_text"] = fq or "请再具体说明一下实现细节与指标。"
            transition(ctx, self.store, State.QUESTION_ASK, Event.EV_EVAL_READY, "follow_up")
            self._emit_technical_question(ctx)
            transition(ctx, self.store, State.ANSWER_WAIT, Event.EV_ANSWER_RECEIVED, "wait")
            await self._save_locked(ctx)
            return ctx

        # next_question: leave follow-up mode and advance to next main id in this experience
        ctx.is_follow_up = False
        ctx.flags.pop("pending_follow_up_text", None)
        ctx.follow_up_count_for_question = 0

        if ctx.experience_question_queue:
            ctx.experience_question_queue.pop(0)

        if ctx.experience_question_queue:
            transition(ctx, self.store, State.QUESTION_ASK, Event.EV_EVAL_READY, "next in exp")
            self._emit_technical_question(ctx)
            transition(ctx, self.store, State.ANSWER_WAIT, Event.EV_ANSWER_RECEIVED, "wait")
            await self._save_locked(ctx)
            return ctx

        # experience finished
        return await self._run_experience_eval_and_advance(ctx)

    async def _run_experience_eval_and_advance(self, ctx: InterviewContext) -> InterviewContext:
        await self._await_pending_technical_score(ctx.session_id)
        loaded = self.store.load_context(ctx.session_id)
        if loaded is not None:
            ctx = loaded
        assert ctx.interview_plan
        transition(ctx, self.store, State.EXPERIENCE_EVAL, Event.EV_EXPERIENCE_DONE, "eval exp")
        # 旧逻辑 ctx.scores[-8:] 再 [-5:] 会截掉本块前几题或混入上一经历块，导致经历小结漏题（如 Q3）
        block_scores = _per_answer_scores_for_experience_block(ctx)
        qa_lines = [f"- {s.question_id}: {s.question_text[:200]}" for s in block_scores]
        if not qa_lines:
            qa_lines = [f"经历 {ctx.current_experience_id}: 见对话记录"]
        qa_blob = "\n".join(qa_lines[:32])
        try:
            ev_dict = await call_llm_json(
                self.llm,
                _pb(ctx).EXPERIENCE_EVAL_SYSTEM,
                _pb(ctx).experience_eval_user(ctx.current_experience_id or "", qa_blob),
            )
            ev = ExperienceSummaryEval.model_validate(ev_dict)
        except Exception:
            ev = ExperienceSummaryEval(
                experience_id=ctx.current_experience_id or "",
                summary_score={"expertise": 3, "clarity": 3, "detailedness": 3},
                strengths=[],
                gaps=[],
                next_experience_focus="",
            )
        ctx.experience_evaluations.append(ev)

        transition(ctx, self.store, State.EXPERIENCE_ADVANCE, Event.EV_EXPERIENCE_EVAL_READY, "advance exp")

        ctx.experience_index += 1
        self._prepare_experience_block(ctx)
        if ctx.experience_question_queue:
            transition(ctx, self.store, State.QUESTION_ASK, Event.EV_NEXT_EXPERIENCE, "next block")
            self._emit_technical_question(ctx)
            transition(ctx, self.store, State.ANSWER_WAIT, Event.EV_ANSWER_RECEIVED, "wait")
            await self._save_locked(ctx)
            return ctx

        return await self._goto_wrap_check(ctx, "no_more_experience")

    async def _generate_personality_questions(self, ctx: InterviewContext) -> list[str]:
        s = _settings()
        n = max(1, s.personality_questions_count)
        if not s.personality_dynamic_questions:
            pb = _pb(ctx)
            return list(pb.PERSONALITY_QUESTIONS[: min(n, len(pb.PERSONALITY_QUESTIONS))])
        digest = _technical_chat_digest_for_personality(ctx)
        pb = _pb(ctx)
        user = pb.personality_questions_plan_user(
            ctx.job_description[:3500],
            json.dumps(ctx.candidate_profile, ensure_ascii=False)[:8000],
            digest,
            n,
        )
        try:
            raw = await call_llm_json(
                self.llm,
                pb.PERSONALITY_QUESTIONS_PLAN_SYSTEM,
                user,
                max_retries=2,
                max_tokens=s.llm_max_tokens_personality_plan,
            )
            qs = raw.get("questions")
            if not isinstance(qs, list):
                qs = []
            out = [str(q).strip() for q in qs if str(q).strip()]
            if len(out) >= n:
                return out[:n]
            for pq in pb.PERSONALITY_QUESTIONS:
                if len(out) >= n:
                    break
                if pq not in out:
                    out.append(pq)
            if len(out) >= n:
                return out[:n]
        except Exception as e:
            log.warning("动态人格题生成失败，回退静态题: %s", e)
        pb = _pb(ctx)
        return list(pb.PERSONALITY_QUESTIONS[: min(n, len(pb.PERSONALITY_QUESTIONS))])

    async def _goto_wrap_check(self, ctx: InterviewContext, reason: str) -> InterviewContext:
        await self._await_pending_technical_score(ctx.session_id)
        loaded = self.store.load_context(ctx.session_id)
        if loaded is not None:
            ctx = loaded
        transition(ctx, self.store, State.WRAP_CHECK, Event.EV_DECISION_WRAP, reason)
        ctx.wrap_check_done = True
        # P1: skip supplement queue — go personality or report
        if ctx.personality_enabled:
            ctx.personality_question_index = 0
            ctx.personality_question_queue = await self._generate_personality_questions(ctx)
            if not ctx.personality_question_queue:
                ctx.personality_question_queue = [_pb(ctx).PERSONALITY_QUESTIONS[0]]
            ctx.current_question_text = ctx.personality_question_queue[0]
            ctx.chat_history.append(ChatTurn(role="assistant", content=ctx.current_question_text, meta={"phase": "personality"}))
            transition(ctx, self.store, State.PERSONALITY_ASK, Event.EV_PERSONALITY_REQUIRED, "personality")
            await self._save_locked(ctx)
            return ctx

        return await self._build_report(ctx)

    async def _handle_personality_answer(self, ctx: InterviewContext, text: str) -> InterviewContext:
        idx = ctx.personality_question_index
        ctx.personality_answers.append({"question": ctx.personality_question_queue[idx], "answer": text})
        ctx.chat_history.append(ChatTurn(role="user", content=text, meta={"phase": "personality"}))
        ctx.personality_question_index += 1
        if ctx.personality_question_index < len(ctx.personality_question_queue):
            ctx.current_question_text = ctx.personality_question_queue[ctx.personality_question_index]
            ctx.chat_history.append(ChatTurn(role="assistant", content=ctx.current_question_text, meta={"phase": "personality"}))
            await self._save_locked(ctx)
            return ctx

        # 最后一题：先落盘再跑人格 LLM/报告，避免长耗时期间另一请求读到缺一条的磁盘状态
        await self._save_locked(ctx)
        transition(ctx, self.store, State.PERSONALITY_EVAL, Event.EV_PERSONALITY_ANSWERS_DONE, "eval pers")
        ctx.personality_profile = await self._fetch_personality_profile_from_llm(ctx)
        return await self._build_report(ctx)

    async def _fetch_personality_profile_from_llm(self, ctx: InterviewContext) -> PersonalityProfile:
        pq = json.dumps(ctx.personality_answers, ensure_ascii=False)
        digest = _technical_chat_digest_for_personality(ctx)
        try:
            pers = await call_llm_json(
                self.llm,
                _pb(ctx).PERSONALITY_EVAL_SYSTEM,
                _pb(ctx).personality_eval_user(pq, digest or "（无技术题摘录）"),
                max_retries=2,
            )
            return PersonalityProfile.model_validate(pers)
        except Exception as e:
            log.warning("人格结构化 LLM 失败 id=%s err=%s", ctx.session_id, e)
            return PersonalityProfile()

    async def _refresh_candidate_profile_from_raw_qa(self, ctx: InterviewContext) -> dict[str, Any]:
        evidence = _raw_qa_evidence_for_profile_refresh(ctx)
        if not evidence:
            return ctx.candidate_profile if isinstance(ctx.candidate_profile, dict) else {}
        base_profile = ctx.candidate_profile if isinstance(ctx.candidate_profile, dict) else {}
        if ctx.locale == "zh":
            system = "你是候选人画像建模助手。仅输出合法 JSON 对象，不要 markdown。"
            user = (
                "请基于“原始面试问答证据（Q/A）”更新候选人画像。\n"
                "重要：不要根据总结或主观推断编造；无法确认的信息保留原值或留空。\n"
                "输出完整 JSON 对象（可沿用现有字段结构）。\n\n"
                f"当前画像(JSON): {json.dumps(base_profile, ensure_ascii=False)[:12000]}\n\n"
                f"简历原文(截断): {str(ctx.resume_raw_text or '')[:5000]}\n\n"
                f"原始问答证据(Q/A): {evidence}"
            )
        else:
            system = "You are a candidate profile modeling assistant. Output strict JSON object only."
            user = (
                "Update the candidate profile strictly from raw interview Q/A evidence.\n"
                "Do not invent facts from summaries or assumptions; keep unknown fields unchanged or empty.\n"
                "Return a full JSON object (you may keep the existing schema).\n\n"
                f"Current profile(JSON): {json.dumps(base_profile, ensure_ascii=False)[:12000]}\n\n"
                f"Resume raw text(truncated): {str(ctx.resume_raw_text or '')[:5000]}\n\n"
                f"Raw Q/A evidence: {evidence}"
            )
        try:
            updated = await call_llm_json(
                self.llm,
                system,
                user,
                max_retries=2,
                max_tokens=_settings().llm_max_tokens_profile_refresh,
            )
            if isinstance(updated, dict) and updated:
                return updated
        except Exception as e:
            log.warning("raw QA profile refresh failed id=%s err=%s", ctx.session_id, e)
        return base_profile

    async def _build_candidate_library_profile_from_raw_qa(
        self,
        ctx: InterviewContext,
        *,
        base_library_profile: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        evidence = _raw_qa_evidence_for_profile_refresh(ctx)
        base_profile = (
            base_library_profile
            if isinstance(base_library_profile, dict)
            else (ctx.candidate_profile if isinstance(ctx.candidate_profile, dict) else {})
        )
        if not evidence:
            return {}
        if ctx.locale == "zh":
            system = "你是候选人库画像助手。仅输出合法 JSON 对象，不要 markdown。"
            user = (
                "请基于原始面试问答证据（Q/A）生成“候选人库画像”（独立于面试流程内画像）。\n"
                "要求：\n"
                "1) 必须包含：summary、target_direction、core_technologies、experience_points。\n"
                "2) experience_points 为数组，每项都要给出 experience_name 与 description（基于对话证据）。\n"
                "3) 不要编造未被证据支持的信息；不确定可写空字符串。\n"
                "4) 输出 JSON 结构如下：\n"
                "{\n"
                '  "summary": "",\n'
                '  "target_direction": "",\n'
                '  "core_technologies": [""],\n'
                '  "experience_points": [{"experience_name":"", "description":"", "evidence":""}],\n'
                '  "updated_from_session_id": ""\n'
                "}\n\n"
                f"当前候选人库画像(JSON): {json.dumps(base_profile, ensure_ascii=False)[:9000]}\n\n"
                f"原始问答证据(Q/A): {evidence}"
            )
        else:
            system = "You are a candidate library profiling assistant. Output strict JSON object only."
            user = (
                "Generate a candidate library profile from raw interview Q/A evidence (independent from interview-flow profile).\n"
                "Required fields: summary, target_direction, core_technologies, experience_points.\n"
                "experience_points must be an array; each item needs experience_name and description based on evidence.\n"
                "Do not invent unsupported facts; keep unknown as empty string.\n"
                "JSON schema:\n"
                "{\n"
                '  "summary": "",\n'
                '  "target_direction": "",\n'
                '  "core_technologies": [""],\n'
                '  "experience_points": [{"experience_name":"", "description":"", "evidence":""}],\n'
                '  "updated_from_session_id": ""\n'
                "}\n\n"
                f"Current candidate library profile(JSON): {json.dumps(base_profile, ensure_ascii=False)[:9000]}\n\n"
                f"Raw Q/A evidence: {evidence}"
            )
        try:
            out = await call_llm_json(
                self.llm,
                system,
                user,
                max_retries=2,
                max_tokens=_settings().llm_max_tokens_profile_refresh,
            )
            if isinstance(out, dict):
                core = out.get("core_technologies")
                exps = out.get("experience_points")
                if not isinstance(core, list):
                    out["core_technologies"] = []
                if not isinstance(exps, list):
                    out["experience_points"] = []
                out["updated_from_session_id"] = ctx.session_id
                out["updated_at"] = utc_now()
                return out
        except Exception as e:
            log.warning("library profile build failed id=%s err=%s", ctx.session_id, e)
        return {}

    async def rebuild_candidate_library_profile(
        self,
        candidate_id: str,
        *,
        session_id: str = "",
    ) -> dict[str, Any]:
        rec = self.candidate_store.get_candidate(candidate_id)
        if not rec:
            return {"ok": False, "error": "candidate not found"}
        sessions = [str(x) for x in (rec.get("sessions") or []) if str(x).strip()]
        if not sessions:
            return {"ok": False, "error": "candidate has no sessions"}

        picked_id = (session_id or "").strip()
        picked_ctx = None
        if picked_id:
            picked_ctx = self.store.load_context(picked_id)
            if not picked_ctx:
                return {"ok": False, "error": "session not found"}
            ctx_cid = str(getattr(picked_ctx, "candidate_id", "") or "")
            # 兼容历史会话：可能没有 candidate_id，但已被显式关联到 rec.sessions
            if ctx_cid and ctx_cid != candidate_id:
                return {"ok": False, "error": "session does not belong to candidate"}
            if picked_ctx.state != State.SESSION_DONE:
                return {"ok": False, "error": "session is not SESSION_DONE"}
        else:
            # 默认选该候选人最近一场已完成会话
            for sid in reversed(sessions):
                ctx = self.store.load_context(sid)
                if not ctx:
                    continue
                if str(getattr(ctx, "candidate_id", "") or "") != candidate_id:
                    continue
                if ctx.state != State.SESSION_DONE:
                    continue
                picked_id = sid
                picked_ctx = ctx
                break
            if not picked_ctx:
                return {"ok": False, "error": "no SESSION_DONE session available"}

        base_lib = rec.get("candidate_library_profile") if isinstance(rec, dict) else {}
        lib_profile = await self._build_candidate_library_profile_from_raw_qa(
            picked_ctx,
            base_library_profile=base_lib if isinstance(base_lib, dict) else {},
        )
        if not isinstance(lib_profile, dict) or not lib_profile:
            return {"ok": False, "error": "library profile build returned empty"}
        self.candidate_store.update_candidate_snapshot(
            candidate_id,
            candidate_library_profile=lib_profile,
            # 同时刷新简历资产路径，保持快照完整
            resume_raw_text=picked_ctx.resume_raw_text,
            resume_pdf_path=picked_ctx.resume_pdf_path,
        )
        return {
            "ok": True,
            "candidate_id": candidate_id,
            "session_id": picked_id,
            "library_profile_updated_at": utc_now(),
            "experience_points_count": len(lib_profile.get("experience_points") or []),
        }

    async def rebuild_candidate_library_profile_all(
        self,
        candidate_id: str,
        *,
        clear_existing: bool = False,
    ) -> dict[str, Any]:
        rec = self.candidate_store.get_candidate(candidate_id)
        if not rec:
            return {"ok": False, "error": "candidate not found"}
        session_ids = [str(x) for x in (rec.get("sessions") or []) if str(x).strip()]
        if not session_ids:
            return {"ok": False, "error": "candidate has no sessions"}

        if clear_existing:
            self.candidate_store.update_candidate_snapshot(candidate_id, candidate_library_profile={})
            current_profile: dict[str, Any] = {}
        else:
            current_profile = rec.get("candidate_library_profile") if isinstance(rec, dict) else {}
            if not isinstance(current_profile, dict):
                current_profile = {}

        rows: list[tuple[str, InterviewContext]] = []
        session_set = set(session_ids)
        for sid in session_ids:
            ctx = self.store.load_context(sid)
            if not ctx:
                continue
            ctx_cid = str(getattr(ctx, "candidate_id", "") or "")
            # 兼容老数据：candidate_id 缺失时，若 sid 在候选人 sessions 清单中，视为同一候选人
            if ctx_cid and ctx_cid != candidate_id:
                continue
            if not ctx_cid and sid not in session_set:
                continue
            if ctx.state != State.SESSION_DONE:
                continue
            rows.append((sid, ctx))
        rows.sort(key=lambda x: str(getattr(x[1], "created_at", "") or ""))
        if not rows:
            return {"ok": False, "error": "no SESSION_DONE session available"}

        merged = 0
        skipped = 0
        failed: list[dict[str, str]] = []
        trace: list[dict[str, Any]] = []
        for sid, ctx in rows:
            try:
                lib_profile = await self._build_candidate_library_profile_from_raw_qa(
                    ctx,
                    base_library_profile=current_profile,
                )
                if not isinstance(lib_profile, dict) or not lib_profile:
                    skipped += 1
                    trace.append({"session_id": sid, "status": "skipped_empty"})
                    continue
                current_profile = lib_profile
                # 每看一场都落盘一次，形成逐场更新
                self.candidate_store.update_candidate_snapshot(
                    candidate_id,
                    candidate_library_profile=current_profile,
                    resume_raw_text=ctx.resume_raw_text,
                    resume_pdf_path=ctx.resume_pdf_path,
                )
                merged += 1
                trace.append(
                    {
                        "session_id": sid,
                        "status": "merged",
                        "experience_points_count": len(current_profile.get("experience_points") or []),
                    }
                )
            except Exception as e:
                failed.append({"session_id": sid, "error": str(e)[:220]})
                trace.append({"session_id": sid, "status": "failed"})
        return {
            "ok": True,
            "candidate_id": candidate_id,
            "sessions_total": len(rows),
            "merged_ok": merged,
            "skipped": skipped,
            "failed": failed,
            "trace": trace,
            "library_profile_updated_at": utc_now(),
            "experience_points_count": len((current_profile or {}).get("experience_points") or []),
        }

    async def _build_report(self, ctx: InterviewContext) -> InterviewContext:
        mem = ctx
        if ctx.personality_enabled and ctx.personality_question_queue:
            need = len(ctx.personality_question_queue)
            if len(ctx.personality_answers) < need:
                raise RuntimeError(
                    f"personality answers incomplete ({len(ctx.personality_answers)}/{need}); "
                    "refusing to build final report"
                )
        await self._await_pending_technical_score(ctx.session_id)
        loaded = self.store.load_context(ctx.session_id)
        if loaded is not None:
            ctx = self._merge_report_ctx_after_load(loaded, mem)
        else:
            ctx = mem
        if ctx.personality_enabled and ctx.personality_question_queue:
            need = len(ctx.personality_question_queue)
            if len(ctx.personality_answers) < need:
                raise RuntimeError(
                    f"personality answers incomplete after merge ({len(ctx.personality_answers)}/{need}); "
                    "refusing to build final report"
                )
        # 历史会话或异常路径下 personality_profile 为空 → 报告页无量表条；在出报告前补跑一次
        if ctx.personality_enabled and ctx.personality_answers and not personality_profile_has_scales(
            ctx.personality_profile
        ):
            ctx.personality_profile = await self._fetch_personality_profile_from_llm(ctx)
            await self._save_locked(ctx)
        transition(ctx, self.store, State.REPORT_BUILD, Event.EV_REPORT_READY, "building report")

        summary = ""
        try:
            if not isinstance(self.llm, FakeLLM):
                summary = await self.llm.complete(
                    _pb(ctx).REPORT_SYSTEM,
                    _zh_summary_inject() if ctx.locale == "zh" else _en_summary_inject()
                    + json.dumps(
                        {
                            "scores": [m.model_dump() for m in ctx.scores],
                            "experience_evaluations": [e.model_dump() for e in ctx.experience_evaluations],
                        },
                        ensure_ascii=False,
                    )[:8000],
                )
        except Exception:
            summary = "报告生成时摘要模型不可用，以下为结构化数据。" if ctx.locale == "zh" else "Summary model unavailable; structured data follows."

        fuku_sections = await self._build_fuku_report_sections(ctx, summary)

        scored_rows = [PerAnswerScore.model_validate(s.model_dump()) for s in ctx.scores]
        scored_rows = dedupe_per_answer_scores_by_question_id(scored_rows)
        ctx.final_report = {
            "session_id": ctx.session_id,
            "locale": ctx.locale,
            "fuku_report_sections": fuku_sections,
            "candidate_profile": ctx.candidate_profile,
            "interview_plan": ctx.interview_plan.model_dump() if ctx.interview_plan else {},
            "per_answer_scores": [m.model_dump() for m in scored_rows],
            "experience_evaluations": [e.model_dump() for e in ctx.experience_evaluations],
            "personality": ctx.personality_profile.model_dump() if ctx.personality_profile else None,
            "overall_summary": summary,
        }
        # 报告完成后，用“原始问答证据”刷新可复用画像（非总结驱动）。
        refreshed_profile = await self._refresh_candidate_profile_from_raw_qa(ctx)
        if isinstance(refreshed_profile, dict) and refreshed_profile:
            ctx.candidate_profile = refreshed_profile
            ctx.final_report["candidate_profile"] = refreshed_profile
        base_lib = {}
        if ctx.candidate_id:
            cur = self.candidate_store.get_candidate(ctx.candidate_id) or {}
            if isinstance(cur.get("candidate_library_profile"), dict):
                base_lib = cur.get("candidate_library_profile") or {}
        library_profile = await self._build_candidate_library_profile_from_raw_qa(
            ctx,
            base_library_profile=base_lib,
        )
        if ctx.candidate_id:
            self.candidate_store.update_candidate_snapshot(
                ctx.candidate_id,
                candidate_profile_snapshot=ctx.candidate_profile,
                candidate_library_profile=library_profile,
                resume_raw_text=ctx.resume_raw_text,
                resume_pdf_path=ctx.resume_pdf_path,
            )
            try:
                delta = _build_session_delta(ctx)
                self.candidate_store.merge_session_delta(ctx.candidate_id, delta)
            except Exception as e:
                log.warning("merge_session_delta failed id=%s err=%s", ctx.session_id, e)
        transition(ctx, self.store, State.SESSION_DONE, Event.EV_REPORT_READY, "done")
        await self._save_locked(ctx)
        return ctx

    async def _build_fuku_report_sections(self, ctx: InterviewContext, hiring_summary: str) -> dict[str, str]:
        # personality_qa 必须完整进 prompt：经历小结若放前面 + [:8000] 会截断导致模型看不到薪资等补充问答
        ev_trimmed: list[dict[str, Any]] = []
        for e in ctx.experience_evaluations:
            d = e.model_dump()
            d["strengths"] = [str(s)[:240] for s in (d.get("strengths") or [])[:6]]
            d["gaps"] = [str(s)[:240] for s in (d.get("gaps") or [])[:6]]
            nf = d.get("next_experience_focus")
            if isinstance(nf, str) and len(nf) > 500:
                d["next_experience_focus"] = nf[:500]
            ev_trimmed.append(d)
        signals: dict[str, Any] = {
            "personality_qa": list(ctx.personality_answers),
            "technical_answers_count": len(ctx.scores),
            "experience_evaluations": ev_trimmed,
        }
        sig_json = json.dumps(signals, ensure_ascii=False)
        max_sig = 14000
        if len(sig_json) > max_sig:
            signals["experience_evaluations"] = [
                {
                    "experience_id": x.get("experience_id"),
                    "strengths": (x.get("strengths") or [])[:3],
                    "gaps": (x.get("gaps") or [])[:3],
                }
                for x in ev_trimmed
            ]
            sig_json = json.dumps(signals, ensure_ascii=False)
        while len(sig_json) > max_sig and signals["experience_evaluations"]:
            signals["experience_evaluations"] = signals["experience_evaluations"][:-1]
            sig_json = json.dumps(signals, ensure_ascii=False)
        if len(sig_json) > max_sig:
            pq_short: list[dict[str, str]] = []
            for row in signals["personality_qa"]:
                if isinstance(row, dict):
                    pq_short.append(
                        {
                            "question": str(row.get("question", ""))[:400],
                            "answer": str(row.get("answer", ""))[:900],
                        }
                    )
            signals["personality_qa"] = pq_short
            signals["experience_evaluations"] = []
            sig_json = json.dumps(signals, ensure_ascii=False)
        pb = _pb(ctx)
        user = pb.fuku_executive_report_user(
            ctx.job_description[:4000],
            json.dumps(ctx.candidate_profile, ensure_ascii=False)[:14000],
            json.dumps(
                ctx.personality_profile.model_dump() if ctx.personality_profile else {},
                ensure_ascii=False,
            )[:6000],
            (hiring_summary or "")[:5000],
            sig_json,
        )
        try:
            raw = await call_llm_json(
                self.llm,
                pb.FUKU_EXECUTIVE_REPORT_SYSTEM,
                user,
                max_retries=2,
                max_tokens=_settings().llm_max_tokens_report,
            )
            return _normalize_fuku_report_sections(raw)
        except Exception as e:
            log.warning("六段式报告版块 LLM 失败，使用规则回退: %s", e)
            return _fallback_fuku_report_sections(ctx)

    def to_public_view(self, ctx: InterviewContext) -> SessionPublicView:
        waiting = ctx.state in (
            State.INTRO_COLLECT,
            State.ANSWER_WAIT,
            State.PERSONALITY_ASK,
        )
        intro_prompt: str | None = None
        if ctx.state == State.INTRO_COLLECT:
            if ctx.intro_phase == "clarify":
                intro_prompt = "画像补充确认（根据已合并信息追问 1～2 点）" if ctx.locale == "zh" else "Profile follow-up (based on merged information, 1-2 clarifications)"
            elif ctx.intro_question_index < len(_pb(ctx).INTRO_QUESTIONS):
                intro_prompt = _pb(ctx).INTRO_QUESTIONS[ctx.intro_question_index]
        tech_fu = ctx.state == State.ANSWER_WAIT and ctx.is_follow_up
        return SessionPublicView(
            session_id=ctx.session_id,
            state=ctx.state,
            current_question_text=ctx.current_question_text,
            technical_is_follow_up=tech_fu,
            waiting_for_answer=waiting,
            intro_prompt=intro_prompt,
            personality_prompt=ctx.current_question_text if ctx.state == State.PERSONALITY_ASK else None,
            chat_history=[t.model_dump() for t in ctx.chat_history[-40:]],
            last_error=ctx.last_error,
            done=ctx.state == State.SESSION_DONE,
            aborted=ctx.state == State.SESSION_ABORTED,
        )
