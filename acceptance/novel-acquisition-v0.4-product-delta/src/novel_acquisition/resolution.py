from __future__ import annotations

import unicodedata
from dataclasses import dataclass
from typing import Any, Literal, Mapping, Sequence


@dataclass(frozen=True)
class CandidateResolution:
    status: Literal["selected", "ambiguous", "not_found"]
    candidates: list[dict[str, Any]]
    selected: dict[str, Any] | None
    reason: str


def _normalize(value: object) -> str:
    normalized = unicodedata.normalize("NFKC", str(value or "")).casefold()
    return "".join(character for character in normalized if character.isalnum())


def candidate_id(candidate: Mapping[str, Any]) -> str:
    site = str(candidate.get("site") or "").strip()
    book_id = str(candidate.get("book_id") or "").strip()
    if not site or not book_id:
        raise ValueError("Candidate is missing site or book_id")
    return f"{site}:{book_id}"


def _decorate(
    candidate: Mapping[str, Any],
    *,
    normalized_title: str,
    normalized_author: str,
    requested_site: str,
) -> dict[str, Any]:
    item = dict(candidate)
    item["candidate_id"] = candidate_id(candidate)
    result_title = _normalize(item.get("title"))
    result_author = _normalize(item.get("author"))
    exact_title = bool(normalized_title) and result_title == normalized_title
    partial_title = bool(normalized_title) and (
        normalized_title in result_title or result_title in normalized_title
    )
    exact_author = bool(normalized_author) and result_author == normalized_author
    exact_site = bool(requested_site) and str(item.get("site") or "") == requested_site

    reasons: list[str] = []
    score = 0
    if exact_title:
        reasons.append("exact_title")
        score += 100
    elif partial_title:
        reasons.append("partial_title")
        score += 40
    if exact_author:
        reasons.append("exact_author")
        score += 30
    if exact_site:
        reasons.append("requested_site")
        score += 20
    item["match_score"] = score
    item["match_reasons"] = reasons
    return item


def resolve_candidates(
    candidates: Sequence[Mapping[str, Any]],
    *,
    title: str,
    author: str = "",
    site: str = "",
    candidate_id_value: str = "",
) -> CandidateResolution:
    normalized_title = _normalize(title)
    if not normalized_title:
        raise ValueError("Book title cannot be empty")
    normalized_author = _normalize(author)
    requested_site = site.strip()

    decorated = [
        _decorate(
            candidate,
            normalized_title=normalized_title,
            normalized_author=normalized_author,
            requested_site=requested_site,
        )
        for candidate in candidates
    ]
    decorated.sort(
        key=lambda item: (
            -int(item["match_score"]),
            int(item.get("priority") or 0),
            str(item["candidate_id"]),
        )
    )

    if candidate_id_value:
        selected = next(
            (item for item in decorated if item["candidate_id"] == candidate_id_value),
            None,
        )
        if selected is None:
            raise ValueError(
                f"Candidate {candidate_id_value!r} is not present in discovery results"
            )
        return CandidateResolution(
            status="selected",
            candidates=decorated,
            selected=selected,
            reason="explicit_candidate",
        )

    eligible = [
        item
        for item in decorated
        if not requested_site or str(item.get("site") or "") == requested_site
    ]
    exact_title_matches = [
        item for item in eligible if "exact_title" in item["match_reasons"]
    ]
    if normalized_author:
        exact_matches = [
            item
            for item in exact_title_matches
            if "exact_author" in item["match_reasons"]
        ]
    else:
        exact_matches = exact_title_matches

    if len(exact_matches) == 1:
        return CandidateResolution(
            status="selected",
            candidates=eligible,
            selected=exact_matches[0],
            reason="unique_exact_match",
        )
    if eligible:
        reason = "multiple_exact_matches" if len(exact_matches) > 1 else "no_unique_exact_match"
        return CandidateResolution(
            status="ambiguous",
            candidates=eligible,
            selected=None,
            reason=reason,
        )
    return CandidateResolution(
        status="not_found",
        candidates=[],
        selected=None,
        reason="no_candidates",
    )
