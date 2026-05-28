import ast
import json
from typing import Any

from pydantic import BaseModel, Field, field_validator


def structure_to_readable_text(obj: Any, depth: int = 0) -> str:
    """将 dict/list 转为多行可读要点（用于 reference_answer 等）。"""
    if depth > 14:
        return str(obj)
    if isinstance(obj, dict):
        lines: list[str] = []
        for k, v in obj.items():
            kk = str(k).replace("_", " ").strip()
            if isinstance(v, (dict, list)):
                inner = structure_to_readable_text(v, depth + 1)
                lines.append(f"{kk}:\n{inner}" if "\n" in inner else f"{kk}: {inner}")
            else:
                lines.append(f"{kk}: {str(v).strip()}")
        return "\n".join(lines)
    if isinstance(obj, list):
        parts: list[str] = []
        for x in obj:
            if isinstance(x, (dict, list)):
                parts.append("• " + structure_to_readable_text(x, depth + 1))
            else:
                parts.append("• " + str(x).strip())
        return "\n".join(parts)
    return str(obj).strip()


def _try_parse_dictish_string(s: str) -> dict | list | None:
    """解析 LLM 输出的类 JSON / Python repr（含单引号 dict）。"""
    t = s.strip()
    if len(t) < 2:
        return None
    try:
        j = json.loads(t)
        if isinstance(j, (dict, list)):
            return j
    except json.JSONDecodeError:
        pass
    if (t.startswith("{") and t.endswith("}")) or (t.startswith("[") and t.endswith("]")):
        try:
            lit = ast.literal_eval(t)
            if isinstance(lit, (dict, list)):
                return lit
        except (ValueError, SyntaxError):
            pass
    return None


class DimensionScore(BaseModel):
    score: int = Field(ge=1, le=5)
    label: str = ""
    rationale: str = ""


class PerAnswerScore(BaseModel):
    question_id: str
    question_text: str
    expertise: DimensionScore
    clarity: DimensionScore
    detailedness: DimensionScore
    improvement_suggestions: list[str] = Field(default_factory=list)
    # 示范性参考答案 / 要点提纲（供报告对照，非候选人原话）
    reference_answer: str = ""

    @field_validator("reference_answer", mode="before")
    @classmethod
    def _coerce_reference_answer(cls, v: Any) -> str:
        if v is None:
            return ""
        if isinstance(v, dict):
            return structure_to_readable_text(v).strip()
        if isinstance(v, list):
            return structure_to_readable_text(v).strip()
        s = str(v).strip()
        if not s:
            return ""
        parsed = _try_parse_dictish_string(s)
        if isinstance(parsed, (dict, list)):
            return structure_to_readable_text(parsed).strip()
        return s


def dedupe_per_answer_scores_by_question_id(scores: list[PerAnswerScore]) -> list[PerAnswerScore]:
    """同一 question_id 在规划中跨多块重复时只保留一条；保留首次出现位置，内容取最后一次评分（更接近最终表现）。"""
    out: list[PerAnswerScore] = []
    index_by_qid: dict[str, int] = {}
    for s in scores:
        qid = (s.question_id or "").strip()
        if not qid:
            out.append(s)
            continue
        if qid not in index_by_qid:
            index_by_qid[qid] = len(out)
            out.append(s)
        else:
            out[index_by_qid[qid]] = s
    return out


def normalize_final_report_per_answer_scores(fr: dict) -> dict:
    """API 返回报告时：逐题去重 + reference_answer 归一化（兼容已落库的旧会话）。"""
    out = dict(fr)
    pas = out.get("per_answer_scores")
    if not isinstance(pas, list) or not pas:
        return out
    try:
        scores = [PerAnswerScore.model_validate(x) for x in pas]
        out["per_answer_scores"] = [m.model_dump() for m in dedupe_per_answer_scores_by_question_id(scores)]
    except Exception:
        pass
    return out


class AnswerDecision(BaseModel):
    decision: str  # follow_up | next_question | wrap_up
    reason: str = ""
    follow_up_question: str | None = None


class ExperienceSummaryEval(BaseModel):
    experience_id: str
    summary_score: dict[str, int] = Field(default_factory=dict)
    strengths: list[str] = Field(default_factory=list)
    gaps: list[str] = Field(default_factory=list)
    next_experience_focus: str = ""


class PersonalityDimension(BaseModel):
    pole_a: str
    pole_b: str
    leaning: str
    rationale: str = ""
    confidence: str = "medium"  # low | medium | high


class PersonalityProfile(BaseModel):
    model_config = {"extra": "ignore"}

    stability: PersonalityDimension | None = None
    thinking: PersonalityDimension | None = None
    social: PersonalityDimension | None = None
    role: PersonalityDimension | None = None
    innovation: PersonalityDimension | None = None


class FinalReport(BaseModel):
    session_id: str
    fuku_report_sections: dict[str, str] = Field(default_factory=dict)
    candidate_profile: dict = Field(default_factory=dict)
    interview_plan: dict = Field(default_factory=dict)
    # per_answer_scores 项可含 reference_answer
    per_answer_scores: list[dict] = Field(default_factory=list)
    experience_evaluations: list[dict] = Field(default_factory=list)
    personality: dict | None = None
    overall_summary: str = ""
