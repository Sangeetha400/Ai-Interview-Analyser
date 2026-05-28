"""PerAnswerScore 归一化与逐题去重。"""

from app.schemas.scores import (
    DimensionScore,
    PerAnswerScore,
    dedupe_per_answer_scores_by_question_id,
    normalize_final_report_per_answer_scores,
)


def test_reference_answer_coerces_python_dict_string():
    raw = (
        "{'situation': 'ERP', 'conflict': 'latency vs batch', "
        "'approach': ['a', 'b'], 'resolution': 'ok'}"
    )
    pa = PerAnswerScore(
        question_id="Q1",
        question_text="t",
        expertise=DimensionScore(score=3, label="x", rationale="r"),
        clarity=DimensionScore(score=3, label="x", rationale="r"),
        detailedness=DimensionScore(score=3, label="x", rationale="r"),
        reference_answer=raw,
    )
    assert "situation:" in pa.reference_answer
    assert "ERP" in pa.reference_answer
    assert "{'situation'" not in pa.reference_answer


def test_reference_answer_coerces_dict():
    pa = PerAnswerScore(
        question_id="Q1",
        question_text="t",
        expertise=DimensionScore(score=3, label="x", rationale="r"),
        clarity=DimensionScore(score=3, label="x", rationale="r"),
        detailedness=DimensionScore(score=3, label="x", rationale="r"),
        reference_answer={"a": 1, "b": {"c": 2}},
    )
    assert "a: 1" in pa.reference_answer or "a:" in pa.reference_answer


def test_dedupe_per_answer_keeps_last_and_order():
    def row(qid: str, score: int) -> PerAnswerScore:
        return PerAnswerScore(
            question_id=qid,
            question_text="same",
            expertise=DimensionScore(score=score, label="L", rationale="r"),
            clarity=DimensionScore(score=3, label="L", rationale="r"),
            detailedness=DimensionScore(score=3, label="L", rationale="r"),
        )

    d = dedupe_per_answer_scores_by_question_id([row("Q1", 1), row("Q4", 2), row("Q4", 5)])
    assert [x.question_id for x in d] == ["Q1", "Q4"]
    assert d[1].expertise.score == 5


def test_normalize_final_report_api_payload():
    fr = {
        "session_id": "x",
        "per_answer_scores": [
            {
                "question_id": "Q4",
                "question_text": "t",
                "expertise": {"score": 2, "label": "a", "rationale": "r"},
                "clarity": {"score": 2, "label": "a", "rationale": "r"},
                "detailedness": {"score": 2, "label": "a", "rationale": "r"},
                "reference_answer": "{'x': 1}",
            },
            {
                "question_id": "Q4",
                "question_text": "t",
                "expertise": {"score": 4, "label": "b", "rationale": "r"},
                "clarity": {"score": 4, "label": "b", "rationale": "r"},
                "detailedness": {"score": 4, "label": "b", "rationale": "r"},
                "reference_answer": "",
            },
        ],
    }
    out = normalize_final_report_per_answer_scores(fr)
    assert len(out["per_answer_scores"]) == 1
    assert out["per_answer_scores"][0]["expertise"]["score"] == 4
