from __future__ import annotations

import json
import math
import re
from collections import Counter
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from typing import Any

from .models import CandidateMetrics

# ---------------------------------------------------------------------------
# Deterministic, mechanical candidate evaluation (v1)
# ---------------------------------------------------------------------------
#
# Every metric below is a pure function of the continuation text and the
# instruction: the same input always yields the same scores, there is no model
# call involved, and nothing is logged. The result is explicitly labelled as a
# heuristic so callers never confuse it with a literary-quality judgement.
#
# Thresholds (module-level constants, tuned for Chinese prose):
#
# length
#   LENGTH_PASS_MIN / LENGTH_WARN_MIN  — non-whitespace char count:
#       >= 100 chars -> pass, 50..99 -> warn, < 50 -> fail.
#       score = min(1.0, char_count / LENGTH_PASS_MIN).
#
# repetition
#   Sentences split on 。！？… and newlines. sentence_dup_ratio counts only the
#   2nd+ occurrence of a normalized (whitespace-stripped) sentence over the
#   total. top_bigram_rate is the most common overlapping two-char bigram over
#   the whitespace-free text divided by the bigram total.
#       dup <= REPETITION_SENTENCE_DUP_PASS and bigram <= REPETITION_BIGRAM_PASS
#           -> pass
#       dup <= REPETITION_SENTENCE_DUP_WARN and bigram <= REPETITION_BIGRAM_WARN
#           -> warn
#       otherwise -> fail
#   score = 1.0 - max(dup_ratio, bigram_rate) clamped to [0, 1].
#   With zero sentences the dimension is "na".
#
# paragraph_rhythm
#   Rhythm units are the newline-separated paragraphs when there are at least
#   RHYTHM_MIN_UNITS of them, otherwise the sentences. Unit char lengths feed
#   mean and coefficient of variation cv = stddev / mean.
#       < RHYTHM_MIN_UNITS units -> na
#       RHYTHM_CV_MIN <= cv <= RHYTHM_CV_MAX -> pass
#       cv < RHYTHM_CV_MIN -> warn (节奏过于单调)
#       cv > RHYTHM_CV_MAX -> fail (节奏失衡)
#   score: pass 1.0, warn 0.5, fail 0.0.
#
# instruction_adherence
#   Tokens are 2+ char runs of the instruction split on CJK/ASCII punctuation
#   and whitespace; pure-Latin runs need ADHERENCE_LATIN_MIN_LEN chars. coverage
#   is the share of tokens appearing as a substring of the continuation. When
#   the instruction carries an explicit 字数 target ("800字"/"800词"),
#   TARGET_LENGTH_RE extracts it and length_compliance rewards the continuation
#   length ratio (1.0 inside [0.5, 1.5]x, 0.5 inside [0.25, 2.0]x, else 0.0).
#       score = ADHERENCE_COVERAGE_WEIGHT * coverage
#               + (ADHERENCE_LENGTH_WEIGHT * length_compliance if target else 0)
#       score >= ADHERENCE_PASS_MIN -> pass, >= ADHERENCE_WARN_MIN -> warn,
#       else fail; no tokens -> na.
#
# overall_score is the mean of non-"na" dimension scores (empty text -> 0.0).
# issues collect one f"{name}: {detail}" line per fail/warn dimension, capped
# at MAX_ISSUES.
#
# Memory bound: every metric runs single-pass linear scans over at most
# EVALUATION_MAX_CHARS characters (the leading window of the continuation) —
# no full-text copies and no object lists proportional to the input size. A
# provider may return up to ~1MB of text, so evaluation must stay bounded
# regardless of output size. When the input exceeds the window the result is
# flagged ``sampled`` and an explanatory entry is prepended to issues: scores
# then describe the sampled window, never the whole text.

EVALUATOR_VERSION = "1.0.0"
DISCLAIMER = "机械指标，仅反映可计算的文本特征，不代表文学质量判断。"
MAX_ISSUES = 5

# Deterministic evaluation window: metrics only ever process the first
# EVALUATION_MAX_CHARS characters of a continuation. Chosen far below the
# ~1MB provider response ceiling so worst-case evaluation is bounded no
# matter how much the provider returns.
EVALUATION_MAX_CHARS = 60_000

# length
LENGTH_PASS_MIN = 100
LENGTH_WARN_MIN = 50

# repetition
REPETITION_SENTENCE_DUP_PASS = 0.05
REPETITION_SENTENCE_DUP_WARN = 0.10
REPETITION_BIGRAM_PASS = 0.12
REPETITION_BIGRAM_WARN = 0.20

# paragraph_rhythm
RHYTHM_MIN_UNITS = 3
RHYTHM_CV_MIN = 0.15
RHYTHM_CV_MAX = 1.2

# instruction_adherence
ADHERENCE_LATIN_MIN_LEN = 3
ADHERENCE_COVERAGE_WEIGHT = 0.7
ADHERENCE_LENGTH_WEIGHT = 0.3
ADHERENCE_PASS_MIN = 0.8
ADHERENCE_WARN_MIN = 0.5
TARGET_LENGTH_RE = re.compile(r"(\d{1,4})\s*[字词]")

_SENTENCE_SPLIT_RE = re.compile(r"[。！？…\n]")
_WHITESPACE_RE = re.compile(r"\s+")
_LATIN_RE = re.compile(r"[A-Za-z]+")
_TOKEN_SPLIT_RE = re.compile(r"[\W_]+")


@dataclass(frozen=True)
class EvaluationDimension:
    name: str  # "length" | "repetition" | "paragraph_rhythm" | "instruction_adherence"
    score: float  # 0.0..1.0
    status: str  # "pass" | "warn" | "fail" | "na" (na only when not applicable)
    detail: str  # zh-CN explanation of what was measured and why
    evidence: dict  # raw numbers


@dataclass(frozen=True)
class EvaluationResult:
    evaluator_version: str  # "1.0.0"
    is_heuristic: bool  # always True
    disclaimer: str  # fixed zh sentence
    dimensions: tuple[EvaluationDimension, ...]
    overall_score: float  # mean of non-na dimension scores
    issues: tuple[str, ...]  # "name: detail" per fail/warn dimension, capped
    sampled: bool  # True when input exceeded the evaluation window
    sampled_input_chars: int  # raw chars of the (windowed) evaluated input
    evaluated_at: str  # ISO-8601 UTC


class CandidateEvaluator:
    def evaluate(self, *, continuation: str, instruction: str) -> EvaluationResult:
        """Score a continuation against mechanical, deterministic metrics.

        Memory-bounded: only the first :data:`EVALUATION_MAX_CHARS` characters
        are processed through linear scans. Inputs beyond the window produce a
        ``sampled`` result (see module docstring) and never raise.
        """
        raw_length = len(continuation)
        text = continuation[:EVALUATION_MAX_CHARS]
        sampled = raw_length > EVALUATION_MAX_CHARS
        dimensions = (
            self._evaluate_length(text, sampled),
            self._evaluate_repetition(text, sampled),
            self._evaluate_paragraph_rhythm(text, sampled),
            self._evaluate_instruction_adherence(text, instruction, sampled),
        )
        scored = [dimension.score for dimension in dimensions if dimension.status != "na"]
        overall_score = sum(scored) / len(scored) if scored else 0.0
        issues: list[str] = []
        if sampled:
            issues.append(
                f"sampled: 正文超 {EVALUATION_MAX_CHARS} 字符，评价基于前 "
                f"{EVALUATION_MAX_CHARS} 字符采样，非全量。"
            )
        for dimension in dimensions:
            if dimension.status in ("fail", "warn"):
                issues.append(f"{dimension.name}: {dimension.detail}")
            if len(issues) >= MAX_ISSUES:
                break
        return EvaluationResult(
            evaluator_version=EVALUATOR_VERSION,
            is_heuristic=True,
            disclaimer=DISCLAIMER,
            dimensions=dimensions,
            overall_score=overall_score,
            issues=tuple(issues),
            sampled=sampled,
            sampled_input_chars=len(text),
            evaluated_at=datetime.now(UTC).isoformat(timespec="microseconds"),
        )

    @staticmethod
    def _char_count(text: str) -> int:
        # Linear scan, O(1) memory: never materialise a whitespace-stripped
        # copy of the (possibly megabyte-sized) text.
        return sum(1 for ch in text if not ch.isspace())

    def _evaluate_length(self, text: str, sampled: bool) -> EvaluationDimension:
        char_count = self._char_count(text)
        if char_count >= LENGTH_PASS_MIN:
            status = "pass"
            detail = f"正文非空白字符 {char_count} 个，达到 {LENGTH_PASS_MIN} 字下限。"
        elif char_count >= LENGTH_WARN_MIN:
            status = "warn"
            detail = (
                f"正文非空白字符 {char_count} 个，低于推荐的 {LENGTH_PASS_MIN} "
                "字下限，篇幅偏短。"
            )
        else:
            status = "fail"
            detail = (
                f"正文非空白字符 {char_count} 个，少于 {LENGTH_WARN_MIN} 字，"
                "内容过短。"
            )
        return EvaluationDimension(
            name="length",
            score=min(1.0, char_count / LENGTH_PASS_MIN),
            status=status,
            detail=detail,
            evidence={"char_count": char_count, "sampled": sampled},
        )

    def _evaluate_repetition(self, text: str, sampled: bool) -> EvaluationDimension:
        # Single linear pass, O(window) memory: sentences are accumulated in
        # one reusable buffer (no split() list of every sentence) and the
        # repeated-sentence count only needs the number of extra occurrences.
        # Character bigrams are counted with a rolling previous char, never by
        # slicing a list of two-char strings out of the text.
        sentence_counts: Counter[str] = Counter()
        current: list[str] = []
        total_sentences = 0
        repeated_sentences = 0
        total_bigrams = 0
        bigram_counts: Counter[str] = Counter()
        prev = ""
        for ch in text:
            if ch.isspace():
                continue
            if prev:
                bigram = prev + ch
                bigram_counts[bigram] += 1
                total_bigrams += 1
            prev = ch
            if ch in "。！？…\n":
                sentence = "".join(current)
                if sentence:
                    total_sentences += 1
                    sentence_counts[sentence] += 1
                    if sentence_counts[sentence] > 1:
                        repeated_sentences += 1
                current = []
            else:
                current.append(ch)
        sentence = "".join(current)
        if sentence:
            total_sentences += 1
            sentence_counts[sentence] += 1
            if sentence_counts[sentence] > 1:
                repeated_sentences += 1
        if not total_sentences:
            return EvaluationDimension(
                name="repetition",
                score=0.0,
                status="na",
                detail="没有可分析的句子，无法评估重复度。",
                evidence={
                    "total_sentences": 0,
                    "repeated_sentences": 0,
                    "sentence_dup_ratio": 0.0,
                    "top_bigram": "",
                    "top_bigram_rate": 0.0,
                    "sampled": sampled,
                },
            )
        sentence_dup_ratio = repeated_sentences / total_sentences
        if total_bigrams:
            top_bigram, top_count = bigram_counts.most_common(1)[0]
            top_bigram_rate = top_count / total_bigrams
        else:
            top_bigram, top_bigram_rate = "", 0.0

        if (
            sentence_dup_ratio <= REPETITION_SENTENCE_DUP_PASS
            and top_bigram_rate <= REPETITION_BIGRAM_PASS
        ):
            status = "pass"
            detail = (
                f"句子重复率 {sentence_dup_ratio:.1%}、高频二字组占比 "
                f"{top_bigram_rate:.1%}，均在可接受范围。"
            )
        elif (
            sentence_dup_ratio <= REPETITION_SENTENCE_DUP_WARN
            and top_bigram_rate <= REPETITION_BIGRAM_WARN
        ):
            status = "warn"
            detail = (
                f"句子重复率 {sentence_dup_ratio:.1%}、高频二字组占比 "
                f"{top_bigram_rate:.1%} 偏高，存在重复倾向。"
            )
        else:
            status = "fail"
            detail = (
                f"句子重复率 {sentence_dup_ratio:.1%}、高频二字组占比 "
                f"{top_bigram_rate:.1%} 过高，内容重复明显。"
            )
        return EvaluationDimension(
            name="repetition",
            score=max(0.0, 1.0 - max(sentence_dup_ratio, top_bigram_rate)),
            status=status,
            detail=detail,
            evidence={
                "total_sentences": total_sentences,
                "repeated_sentences": repeated_sentences,
                "sentence_dup_ratio": sentence_dup_ratio,
                "top_bigram": top_bigram,
                "top_bigram_rate": top_bigram_rate,
                "sampled": sampled,
            },
        )

    def _evaluate_paragraph_rhythm(self, text: str, sampled: bool) -> EvaluationDimension:
        # Linear scans building only a list of unit lengths (ints), never a
        # list of unit strings for the whole text.
        paragraph_lengths = _unit_lengths(text, "\n")
        if len(paragraph_lengths) >= RHYTHM_MIN_UNITS:
            lengths = paragraph_lengths
            unit_kind = "paragraph"
        else:
            lengths = _unit_lengths(text, "。！？…\n")
            unit_kind = "sentence"
        if len(lengths) < RHYTHM_MIN_UNITS:
            return EvaluationDimension(
                name="paragraph_rhythm",
                score=0.0,
                status="na",
                detail=(
                    f"文本过短，{unit_kind}节奏单元不足 {RHYTHM_MIN_UNITS} 个，"
                    "无法评估节奏。"
                ),
                evidence={
                    "unit_kind": unit_kind,
                    "unit_count": len(lengths),
                    "mean_length": 0.0,
                    "cv": None,
                    "sampled": sampled,
                },
            )
        mean_length = sum(lengths) / len(lengths)
        variance = sum((length - mean_length) ** 2 for length in lengths) / len(lengths)
        cv = math.sqrt(variance) / mean_length if mean_length > 0 else 0.0
        unit_label = "段落" if unit_kind == "paragraph" else "句子"
        if RHYTHM_CV_MIN <= cv <= RHYTHM_CV_MAX:
            status = "pass"
            detail = (
                f"{unit_label}长度变异系数 {cv:.3f} 处于合理区间"
                f"（{RHYTHM_CV_MIN}–{RHYTHM_CV_MAX}）。"
            )
            score = 1.0
        elif cv < RHYTHM_CV_MIN:
            status = "warn"
            detail = (
                f"节奏过于单调：{unit_label}长度变异系数 {cv:.3f} "
                f"低于 {RHYTHM_CV_MIN}，各单元长度几乎一致。"
            )
            score = 0.5
        else:
            status = "fail"
            detail = (
                f"节奏失衡：{unit_label}长度变异系数 {cv:.3f} "
                f"高于 {RHYTHM_CV_MAX}，单元长度落差过大。"
            )
            score = 0.0
        return EvaluationDimension(
            name="paragraph_rhythm",
            score=score,
            status=status,
            detail=detail,
            evidence={
                "unit_kind": unit_kind,
                "unit_count": len(lengths),
                "mean_length": mean_length,
                "cv": cv,
                "sampled": sampled,
            },
        )

    def _evaluate_instruction_adherence(
        self, text: str, instruction: str, sampled: bool
    ) -> EvaluationDimension:
        tokens: list[str] = []
        for run in _TOKEN_SPLIT_RE.split(instruction):
            if not run:
                continue
            if _LATIN_RE.fullmatch(run):
                if len(run) >= ADHERENCE_LATIN_MIN_LEN:
                    tokens.append(run)
            elif len(run) >= 2:
                tokens.append(run)
        if not tokens:
            return EvaluationDimension(
                name="instruction_adherence",
                score=0.0,
                status="na",
                detail="指令中没有可提取的词语，无法评估指令遵从度。",
                evidence={
                    "instruction_tokens": 0,
                    "matched_tokens": 0,
                    "coverage": 0.0,
                    "target_length": None,
                    "length_compliance": None,
                    "sampled": sampled,
                },
            )
        matched_tokens = sum(1 for token in tokens if token in text)
        coverage = matched_tokens / len(tokens)

        target_match = TARGET_LENGTH_RE.search(instruction)
        target_length = int(target_match.group(1)) if target_match else None
        length_compliance: float | None = None
        if target_length is not None:
            char_count = self._char_count(text)
            if 0.5 * target_length <= char_count <= 1.5 * target_length:
                length_compliance = 1.0
            elif 0.25 * target_length <= char_count <= 2.0 * target_length:
                length_compliance = 0.5
            else:
                length_compliance = 0.0

        score = ADHERENCE_COVERAGE_WEIGHT * coverage
        if length_compliance is not None:
            score += ADHERENCE_LENGTH_WEIGHT * length_compliance

        compliance_text = (
            f"长度合规度 {length_compliance:.0%}" if length_compliance is not None else "无目标长度"
        )
        if score >= ADHERENCE_PASS_MIN:
            status = "pass"
            detail = (
                f"指令关键词覆盖率 {coverage:.0%}，{compliance_text}，遵从良好。"
            )
        elif score >= ADHERENCE_WARN_MIN:
            status = "warn"
            detail = (
                f"指令关键词覆盖率 {coverage:.0%}，{compliance_text}，仅部分遵从。"
            )
        else:
            status = "fail"
            detail = (
                f"指令关键词覆盖率 {coverage:.0%}，{compliance_text}，遵从不足。"
            )
        return EvaluationDimension(
            name="instruction_adherence",
            score=score,
            status=status,
            detail=detail,
            evidence={
                "instruction_tokens": len(tokens),
                "matched_tokens": matched_tokens,
                "coverage": coverage,
                "target_length": target_length,
                "length_compliance": length_compliance,
                "sampled": sampled,
            },
        )


def _unit_lengths(text: str, delimiters: str) -> list[int]:
    """Return the char lengths of whitespace-stripped runs between delimiters.

    Single linear pass building only a list of ints (O(units) memory); never
    materialises the units themselves, so megabyte-sized inputs stay bounded
    by the evaluation window.
    """
    lengths: list[int] = []
    current = 0
    for ch in text:
        if ch in delimiters:
            if current > 0:
                lengths.append(current)
                current = 0
        elif not ch.isspace():
            current += 1
    if current > 0:
        lengths.append(current)
    return lengths


def eval_to_dict(result: EvaluationResult) -> dict[str, Any]:
    """Flatten an EvaluationResult for storage / API responses."""
    return {
        "evaluator_version": result.evaluator_version,
        "is_heuristic": result.is_heuristic,
        "disclaimer": result.disclaimer,
        "overall_score": result.overall_score,
        "dimensions": [asdict(dimension) for dimension in result.dimensions],
        "issues": list(result.issues),
        "sampled": result.sampled,
        "sampled_input_chars": result.sampled_input_chars,
        "evaluated_at": result.evaluated_at,
    }


def eval_from_dict(data: dict[str, Any], candidate_id: str) -> CandidateMetrics:
    """Rebuild persisted CandidateMetrics from an eval_to_dict payload."""
    return CandidateMetrics(
        candidate_id=candidate_id,
        evaluator_version=data["evaluator_version"],
        dimensions_json=json.dumps(data["dimensions"], ensure_ascii=False),
        issues_json=json.dumps(data["issues"], ensure_ascii=False),
        overall_score=data["overall_score"],
        is_heuristic=data["is_heuristic"],
        disclaimer=data["disclaimer"],
        sampled=bool(data.get("sampled", False)),
        sampled_input_chars=int(data.get("sampled_input_chars", 0)),
        evaluated_at=data["evaluated_at"],
    )


def metrics_to_dict(metrics: CandidateMetrics) -> dict[str, Any]:
    """Expand persisted CandidateMetrics back to the eval_to_dict shape."""
    return {
        "evaluator_version": metrics.evaluator_version,
        "is_heuristic": metrics.is_heuristic,
        "disclaimer": metrics.disclaimer,
        "overall_score": metrics.overall_score,
        "dimensions": json.loads(metrics.dimensions_json),
        "issues": json.loads(metrics.issues_json),
        "sampled": metrics.sampled,
        "sampled_input_chars": metrics.sampled_input_chars,
        "evaluated_at": metrics.evaluated_at,
    }