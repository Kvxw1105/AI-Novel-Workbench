from __future__ import annotations

import tracemalloc

import pytest

from novel_workbench import evaluation as evaluation_module
from novel_workbench.evaluation import (
    DISCLAIMER,
    EVALUATOR_VERSION,
    CandidateEvaluator,
    eval_from_dict,
    eval_to_dict,
    metrics_to_dict,
)
from novel_workbench.models import CandidateMetrics


def evaluate(continuation: str, instruction: str = "推进未知威胁"):
    return CandidateEvaluator().evaluate(continuation=continuation, instruction=instruction)


def find_dimension(result, name: str):
    for dimension in result.dimensions:
        if dimension.name == name:
            return dimension
    raise AssertionError(f"missing dimension {name!r}")


def test_evaluation_is_deterministic_for_same_input():
    continuation = "雾里的广播再次响起，他叫出了名字。沈砚把坐标记进了腕表。"
    first = eval_to_dict(evaluate(continuation, "沈砚 广播"))
    second = eval_to_dict(evaluate(continuation, "沈砚 广播"))

    first.pop("evaluated_at")
    second.pop("evaluated_at")
    assert first == second


def test_length_boundaries():
    evaluator = CandidateEvaluator()
    assert find_dimension(evaluate("字" * 100), "length").status == "pass"
    assert find_dimension(evaluate("字" * 99), "length").status == "warn"
    assert find_dimension(evaluate("字" * 50), "length").status == "warn"
    assert find_dimension(evaluate("字" * 49), "length").status == "fail"
    dimension = find_dimension(evaluate("字" * 49), "length")
    assert dimension.evidence["char_count"] == 49
    assert 0.0 <= dimension.score <= 1.0


def test_repetition_flags_duplicate_sentences():
    continuation = "他走了。他走了。他走了。他走了。他走了。"
    repetition = find_dimension(evaluate(continuation), "repetition")

    assert repetition.status == "fail"
    assert repetition.evidence["total_sentences"] == 5
    assert repetition.evidence["repeated_sentences"] == 4
    assert repetition.evidence["sentence_dup_ratio"] == pytest.approx(0.8)


def test_repetition_passes_distinct_sentences():
    continuation = "雾里有人。他叫出了名字。沈砚没有回头。"
    repetition = find_dimension(evaluate(continuation), "repetition")

    assert repetition.evidence["sentence_dup_ratio"] == 0.0
    assert repetition.status == "pass"


def test_rhythm_is_na_on_short_text():
    rhythm = find_dimension(evaluate("短。"), "paragraph_rhythm")

    assert rhythm.status == "na"
    assert rhythm.evidence["unit_count"] < 3


def test_rhythm_warns_on_monotonous_lengths():
    rhythm = find_dimension(evaluate("AAAA\nBBBB\nCCCC"), "paragraph_rhythm")

    assert rhythm.status == "warn"
    assert "单调" in rhythm.detail
    assert rhythm.evidence["cv"] == 0.0
    assert rhythm.evidence["unit_kind"] == "paragraph"


def test_rhythm_passes_on_varied_lengths():
    rhythm = find_dimension(evaluate("AAAA\nBBBBBBBB\nCC"), "paragraph_rhythm")

    assert rhythm.status == "pass"
    assert 0.0 <= rhythm.evidence["cv"] <= 1.2


def test_adherence_coverage_math():
    result = evaluate("沈砚和林见鹿出现。", "包含 沈砚 与 林见鹿")
    adherence = find_dimension(result, "instruction_adherence")

    assert adherence.evidence["instruction_tokens"] == 3
    assert adherence.evidence["matched_tokens"] == 2
    assert adherence.evidence["coverage"] == pytest.approx(2 / 3)
    assert adherence.evidence["target_length"] is None
    assert adherence.score == pytest.approx(0.7 * 2 / 3)


def test_adherence_target_length_full_compliance():
    continuation = "沈砚" + "字" * 393 + "共800字"
    result = evaluate(continuation, "沈砚 800字")
    adherence = find_dimension(result, "instruction_adherence")

    assert adherence.evidence["target_length"] == 800
    assert adherence.evidence["length_compliance"] == 1.0
    assert adherence.evidence["coverage"] == 1.0
    assert adherence.status == "pass"
    assert adherence.score == pytest.approx(1.0)


def test_adherence_target_length_partial_compliance():
    continuation = "沈砚" + "字" * 193 + "共800字"
    adherence = find_dimension(evaluate(continuation, "沈砚 800字"), "instruction_adherence")

    assert adherence.evidence["length_compliance"] == 0.5
    assert adherence.status == "pass"


def test_adherence_target_length_zero_compliance():
    continuation = "沈砚共800字"
    adherence = find_dimension(evaluate(continuation, "沈砚 800字"), "instruction_adherence")

    assert adherence.evidence["length_compliance"] == 0.0
    assert adherence.status == "warn"


def test_empty_continuation_does_not_raise_and_overall_is_zero():
    result = evaluate("   \n\t", "推进")

    assert result.overall_score == 0.0
    assert find_dimension(result, "length").status == "fail"
    assert find_dimension(result, "repetition").status == "na"
    assert find_dimension(result, "paragraph_rhythm").status == "na"
    assert result.issues


def test_adherence_is_na_without_extractable_tokens():
    adherence = find_dimension(evaluate("你好吗。我很好。他走了。", "   "), "instruction_adherence")

    assert adherence.status == "na"
    assert adherence.evidence["instruction_tokens"] == 0


def test_result_metadata():
    result = evaluate("雾里的广播再次响起，他叫出了名字。")

    assert result.evaluator_version == EVALUATOR_VERSION == "1.0.0"
    assert result.is_heuristic is True
    assert result.disclaimer == DISCLAIMER
    assert result.disclaimer  # non-empty
    assert result.evaluated_at  # ISO-8601 string present


def test_all_scores_are_bounded():
    for continuation in ("", "短。", "字" * 120, "AAAA\nBBBBBBBB\nCC", "他走了。" * 6):
        result = evaluate(continuation)
        assert 0.0 <= result.overall_score <= 1.0
        for dimension in result.dimensions:
            assert 0.0 <= dimension.score <= 1.0


def test_issues_collect_fail_warn_lines():
    result = evaluate("短。", "missing-token-xyz")

    assert result.issues
    assert len(result.issues) <= 5
    for line in result.issues:
        name = line.split(": ", 1)[0]
        assert name in {
            "length",
            "repetition",
            "paragraph_rhythm",
            "instruction_adherence",
        }


def test_eval_to_dict_round_trip():
    result = evaluate("雾里的广播再次响起。他叫出了名字。沈砚记住了坐标。", "沈砚 广播")
    data = eval_to_dict(result)

    assert set(data) == {
        "evaluator_version",
        "is_heuristic",
        "disclaimer",
        "overall_score",
        "dimensions",
        "issues",
        "sampled",
        "sampled_input_chars",
        "evaluated_at",
    }
    assert data["sampled"] is False
    assert len(data["dimensions"]) == 4
    assert set(data["dimensions"][0]) == {"name", "score", "status", "detail", "evidence"}

    metrics = eval_from_dict(data, "candidate-1")
    assert isinstance(metrics, CandidateMetrics)
    assert metrics.candidate_id == "candidate-1"
    assert metrics.evaluator_version == "1.0.0"
    assert metrics.overall_score == result.overall_score
    assert metrics.disclaimer == DISCLAIMER
    assert metrics.sampled is False

    assert metrics_to_dict(metrics) == data
    assert evaluation_module.MAX_ISSUES == 5

# ---------------------------------------------------------------------------
# Bounded evaluation window: sampling + memory shape
# ---------------------------------------------------------------------------


def test_oversized_input_is_sampled_and_flagged():
    continuation = "他记住了坐标。雾里广播再次响起。" * 100_000
    result = evaluate(continuation, "广播 坐标")

    assert result.sampled is True
    assert result.sampled_input_chars == evaluation_module.EVALUATION_MAX_CHARS
    assert any(issue.startswith("sampled:") for issue in result.issues)
    for dimension in result.dimensions:
        assert dimension.evidence["sampled"] is True


def test_sampled_result_matches_prefix_window_evaluation():
    # Sampling is a deterministic prefix window, not a random draw: every
    # scored dimension of an oversized input equals the same dimension scored
    # on the windowed prefix alone.
    full = "雾起，" * 40_000 + "灯灭。" * 40_000
    prefix = full[: evaluation_module.EVALUATION_MAX_CHARS]

    full_result = evaluate(full, "雾 灯")
    prefix_result = evaluate(prefix, "雾 灯")
    assert full_result.sampled is True
    assert prefix_result.sampled is False
    for full_dim, prefix_dim in zip(full_result.dimensions, prefix_result.dimensions):
        assert full_dim.name == prefix_dim.name
        assert full_dim.score == prefix_dim.score
        assert full_dim.status == prefix_dim.status
        assert full_dim.detail == prefix_dim.detail


def test_sampled_evaluation_is_stable_across_runs():
    continuation = "重复的句子出现了。重复的句子出现了。" * 50_000
    first = eval_to_dict(evaluate(continuation, "句子"))
    second = eval_to_dict(evaluate(continuation, "句子"))
    first.pop("evaluated_at")
    second.pop("evaluated_at")
    assert first == second


def test_megabyte_input_evaluation_is_memory_bounded():
    # ~1MB of text, close to the provider response ceiling: evaluation must
    # process only the evaluation window and never materialise memory
    # proportional to the input. The ceiling is a loose byte bound (no timing
    # threshold), proving input-size independence without wall-clock flakiness.
    continuation = "雾里的广播响起。他记住了坐标。" * 60_000
    tracemalloc.start()
    try:
        evaluate(continuation, "广播 坐标")
        _, peak = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()
    assert peak < 64 * 1024 * 1024
