from __future__ import annotations

import json
import sqlite3

import pytest

SAMPLE_OUTLINE = """前提：一艘失踪三年的科考船突然向港口发送只属于一名调查员的私人记忆。
- 角色：沈砚：调查员：追查船只失踪真相的港口调查员
- 角色：林见鹿：生物学家：科考船幸存成员
- 规则：近未来科技设定，潮汐信号服从已知物理规律
## 第一章 陌生的呼叫
## 第二章 记忆错位
"""


def make_service(repository, adapter=None):
    from novel_workbench.service import BlueprintService, DeterministicModelAdapter

    return BlueprintService(repository, adapter or DeterministicModelAdapter())


def make_project(repository):
    return repository.create_project(title="烬海回声", premise="", genre="悬疑")


class StaticOutlineAdapter:
    """Fake adapter returning a fixed JSON text (or raising on demand)."""

    provider_name = "static"

    def __init__(self, raw_outline: str | None = None, error: Exception | None = None):
        self.raw_outline = raw_outline
        self.error = error

    def generate(self, *, chapter, instruction):  # pragma: no cover - unused
        raise AssertionError("generate must not be called for blueprints")

    def normalize_outline(self, *, source_text, source_format):
        if self.error is not None:
            raise self.error
        return self.raw_outline


def table_counts(repository) -> dict:
    with sqlite3.connect(repository.database.path) as connection:
        return {
            table: connection.execute(
                f"SELECT COUNT(*) FROM {table}"
            ).fetchone()[0]
            for table in (
                "blueprint_candidates",
                "blueprints",
                "chapters",
                "candidates",
                "commits",
                "narrative_state_snapshots",
            )
        }


# ---------------------------------------------------------------------------
# Candidate generation / listing
# ---------------------------------------------------------------------------


def test_generate_blueprint_candidate_persists_pending_draft(repository):
    project = make_project(repository)
    service = make_service(repository)

    candidate = service.generate_blueprint_candidate(
        project.id, source_text=SAMPLE_OUTLINE, source_format="markdown"
    )

    assert candidate.status == "pending"
    assert candidate.accepted_at is None
    assert candidate.premise == "一艘失踪三年的科考船突然向港口发送只属于一名调查员的私人记忆。"
    assert candidate.characters[0].name == "沈砚"
    assert candidate.characters[0].role == "调查员"
    assert [plan.number for plan in candidate.chapter_plans] == [1, 2]
    assert candidate.world_rules == (
        "规则：近未来科技设定，潮汐信号服从已知物理规律",
    )

    listed = service.list_blueprint_candidates(project.id)
    assert len(listed) == 1
    assert listed[0].id == candidate.id
    assert service.repository.get_blueprint_candidate(candidate.id).id == candidate.id


def test_generate_blueprint_candidate_does_not_touch_chapters_or_candidates(
    repository,
):
    project = make_project(repository)
    service = make_service(repository)

    service.generate_blueprint_candidate(
        project.id, source_text=SAMPLE_OUTLINE, source_format="markdown"
    )

    counts = table_counts(repository)
    assert counts["blueprint_candidates"] == 1
    assert counts["blueprints"] == 0
    # The chapter canon/revision and the chapter-candidate pipeline stay put.
    assert counts["chapters"] == 1
    assert counts["candidates"] == 0
    assert repository.get_project(project.id).chapters[0].revision == 0


def test_generate_blueprint_candidate_missing_project_raises_not_found(repository):
    from novel_workbench.repository import RepositoryNotFoundError

    service = make_service(repository)
    with pytest.raises(RepositoryNotFoundError):
        service.generate_blueprint_candidate(
            "no-such-project", source_text=SAMPLE_OUTLINE, source_format="markdown"
        )


def test_list_blueprint_candidates_orders_newest_first(repository):
    project = make_project(repository)
    service = make_service(repository)
    first = service.generate_blueprint_candidate(
        project.id, source_text=SAMPLE_OUTLINE, source_format="markdown"
    )
    second = service.generate_blueprint_candidate(
        project.id,
        source_text="前提：换了一个前提。\n## 第一章 新章",
        source_format="plain_text",
    )

    listed = service.list_blueprint_candidates(project.id)

    assert [item.id for item in listed] == [second.id, first.id]


# ---------------------------------------------------------------------------
# Reject
# ---------------------------------------------------------------------------


def test_reject_blueprint_candidate(repository):
    from novel_workbench.service import StaleBlueprintCandidateError

    project = make_project(repository)
    service = make_service(repository)
    candidate = service.generate_blueprint_candidate(
        project.id, source_text=SAMPLE_OUTLINE, source_format="markdown"
    )

    rejected = service.reject_blueprint_candidate(candidate.id)

    assert rejected.status == "rejected"
    assert service.get_applied_blueprint(project.id) is None
    with pytest.raises(StaleBlueprintCandidateError) as caught:
        service.reject_blueprint_candidate(candidate.id)
    assert caught.value.candidate_id == candidate.id
    assert caught.value.status == "rejected"


# ---------------------------------------------------------------------------
# Accept
# ---------------------------------------------------------------------------


def test_accept_blueprint_candidate_applies_and_increments_revision(repository):
    project = make_project(repository)
    service = make_service(repository)
    first = service.generate_blueprint_candidate(
        project.id, source_text=SAMPLE_OUTLINE, source_format="markdown"
    )

    result = service.accept_blueprint_candidate(first.id)

    assert result.candidate.status == "accepted"
    assert result.candidate.accepted_at is not None
    assert result.blueprint.revision == 1
    assert result.blueprint.project_id == project.id
    assert result.blueprint.candidate_id == first.id
    assert result.blueprint.premise == first.premise
    assert [plan.number for plan in result.blueprint.chapter_plans] == [1, 2]

    applied = service.get_applied_blueprint(project.id)
    assert applied is not None
    assert applied.id == result.blueprint.id

    # A second blueprint candidate bumps the revision instead of failing.
    second = service.generate_blueprint_candidate(
        project.id,
        source_text="前提：换了新前提。\n## 第一章 新章",
        source_format="plain_text",
    )
    second_result = service.accept_blueprint_candidate(second.id)
    assert second_result.blueprint.revision == 2
    assert second_result.blueprint.premise == "换了新前提。"
    reloaded = service.get_applied_blueprint(project.id)
    assert reloaded is not None
    assert reloaded.revision == 2
    assert reloaded.premise == "换了新前提。"


def test_accept_same_candidate_twice_conflicts(repository):
    from novel_workbench.service import StaleBlueprintCandidateError

    project = make_project(repository)
    service = make_service(repository)
    candidate = service.generate_blueprint_candidate(
        project.id, source_text=SAMPLE_OUTLINE, source_format="markdown"
    )
    service.accept_blueprint_candidate(candidate.id)

    with pytest.raises(StaleBlueprintCandidateError) as caught:
        service.accept_blueprint_candidate(candidate.id)
    assert caught.value.status == "accepted"


def test_accept_rejected_candidate_conflicts(repository):
    from novel_workbench.service import StaleBlueprintCandidateError

    project = make_project(repository)
    service = make_service(repository)
    candidate = service.generate_blueprint_candidate(
        project.id, source_text=SAMPLE_OUTLINE, source_format="markdown"
    )
    service.reject_blueprint_candidate(candidate.id)

    with pytest.raises(StaleBlueprintCandidateError) as caught:
        service.accept_blueprint_candidate(candidate.id)
    assert caught.value.status == "rejected"


def test_accept_missing_candidate_raises_not_found(repository):
    from novel_workbench.repository import RepositoryNotFoundError

    service = make_service(repository)
    with pytest.raises(RepositoryNotFoundError):
        service.accept_blueprint_candidate("no-such-candidate")


def test_accept_blueprint_creates_no_chapters_or_candidates(repository):
    project = make_project(repository)
    service = make_service(repository)
    candidate = service.generate_blueprint_candidate(
        project.id, source_text=SAMPLE_OUTLINE, source_format="markdown"
    )

    service.accept_blueprint_candidate(candidate.id)

    counts = table_counts(repository)
    assert counts["blueprints"] == 1
    assert counts["blueprint_candidates"] == 1
    # Accepting a blueprint never touches the chapter pipeline.
    assert counts["chapters"] == 1
    assert counts["candidates"] == 0
    assert counts["commits"] == 0
    assert counts["narrative_state_snapshots"] == 0


def test_get_applied_blueprint_returns_none_without_blueprint(repository):
    project = make_project(repository)
    service = make_service(repository)

    assert service.get_applied_blueprint(project.id) is None


# ---------------------------------------------------------------------------
# Schema validation failures: zero writes
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "raw_outline",
    [
        "not-json{",
        json.dumps({"premise": "只有前提"}),
        json.dumps({"premise": "前提", "chapter_plans": []}),
        json.dumps({"premise": "", "chapter_plans": [{"number": 1, "title": "章"}]}),
    ],
)
def test_invalid_outline_raises_validation_error_with_zero_writes(
    repository, raw_outline
):
    from novel_workbench.service import BlueprintValidationError

    project = make_project(repository)
    service = make_service(repository, StaticOutlineAdapter(raw_outline=raw_outline))

    with pytest.raises(BlueprintValidationError):
        service.generate_blueprint_candidate(
            project.id, source_text=SAMPLE_OUTLINE, source_format="markdown"
        )

    counts = table_counts(repository)
    assert counts["blueprint_candidates"] == 0
    assert counts["blueprints"] == 0
    assert counts["chapters"] == 1
    assert repository.get_project(project.id).chapters[0].canon_text == ""


def test_model_request_error_propagates_with_zero_writes(repository):
    from novel_workbench.adapters import ModelRequestError

    project = make_project(repository)
    adapter = StaticOutlineAdapter(
        error=ModelRequestError("openai-compatible provider returned HTTP 500")
    )
    service = make_service(repository, adapter)

    with pytest.raises(ModelRequestError):
        service.generate_blueprint_candidate(
            project.id, source_text=SAMPLE_OUTLINE, source_format="markdown"
        )

    counts = table_counts(repository)
    assert counts["blueprint_candidates"] == 0
    assert counts["blueprints"] == 0


def test_model_configuration_error_propagates_with_zero_writes(repository):
    from novel_workbench.adapters import ModelConfigurationError

    project = make_project(repository)
    adapter = StaticOutlineAdapter(
        error=ModelConfigurationError("provider config missing")
    )
    service = make_service(repository, adapter)

    with pytest.raises(ModelConfigurationError):
        service.generate_blueprint_candidate(
            project.id, source_text=SAMPLE_OUTLINE, source_format="markdown"
        )

    counts = table_counts(repository)
    assert counts["blueprint_candidates"] == 0
    assert counts["blueprints"] == 0