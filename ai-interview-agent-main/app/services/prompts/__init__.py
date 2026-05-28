"""Prompt bundles by locale. Import this module instead of individual zh/en modules."""

from __future__ import annotations

from typing import Literal, Protocol

from app.services.prompts import en, zh

_bundle_for: dict[Literal["zh", "en"], object] = {
    "zh": zh,
    "en": en,
}


class PromptBundle(Protocol):
    """Protocol exposing all prompt symbols a caller may need."""

    PLANNING_SYSTEM: str
    INTRO_MERGE_SYSTEM: str
    PROFILE_GAP_SYSTEM: str
    SCORING_SYSTEM: str
    DECISION_SYSTEM: str
    EXPERIENCE_EVAL_SYSTEM: str
    PERSONALITY_EVAL_SYSTEM: str
    PERSONALITY_QUESTIONS_PLAN_SYSTEM: str
    REPORT_SYSTEM: str
    FUKU_EXECUTIVE_REPORT_SYSTEM: str

    INTRO_QUESTIONS: list[str]
    PERSONALITY_QUESTIONS: list[str]

    def planning_user(self, job_description: str, candidate_background: str) -> str: ...
    def intro_merge_user(self, draft: str, intro_dialog: str) -> str: ...
    def profile_gap_user(self, merged_profile: str, job_description: str, intro_dialog: str) -> str: ...
    def score_user(self, question: str, answer: str) -> str: ...
    def decision_user(
        self,
        main_question: str,
        displayed_question: str,
        answer: str,
        follow_up_directions: list[str],
        followups_used: int,
        max_followups: int,
    ) -> str: ...
    def experience_eval_user(self, experience_label: str, qa_summary: str) -> str: ...
    def personality_eval_user(self, personality_qa: str, evidence_snippets: str) -> str: ...
    def personality_questions_plan_user(
        self,
        job_description: str,
        candidate_profile_json: str,
        technical_digest: str,
        num_questions: int,
    ) -> str: ...
    def fuku_executive_report_user(
        self,
        job_description: str,
        candidate_profile_json: str,
        personality_json: str,
        hiring_summary: str,
        interview_signals_json: str,
    ) -> str: ...


def get_bundle(locale: str) -> PromptBundle:
    """Return the prompt bundle for the given locale (zh | en)."""
    return _bundle_for.get(locale, zh)  # type: ignore[return-value]
