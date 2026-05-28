from pydantic import BaseModel, Field, field_validator


class PlannedQuestion(BaseModel):
    question_id: str
    target_experience: str = ""
    ability_dimension: str = ""
    main_question: str
    follow_up_directions: list[str] = Field(default_factory=list)
    expected_depth: str = ""

    @field_validator("follow_up_directions", mode="before")
    @classmethod
    def _coerce_follow_up_directions(cls, v):
        """LLM 有时输出整段字符串而非 JSON 数组，兼容为单元素列表。"""
        if v is None:
            return []
        if isinstance(v, str):
            s = v.strip()
            return [s] if s else []
        if isinstance(v, list):
            return [str(x).strip() for x in v if str(x).strip()]
        return []


class ExperienceBlock(BaseModel):
    experience_id: str
    target_experience: str
    question_ids: list[str]


class InterviewPlan(BaseModel):
    interview_plan: list[PlannedQuestion] = Field(default_factory=list)
    question_order: list[str] = Field(default_factory=list)
    experience_blocks: list[ExperienceBlock] = Field(default_factory=list)
    estimated_duration: str = ""
