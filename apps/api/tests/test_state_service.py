from __future__ import annotations

import sqlite3

import pytest


def make_state_service(repository):
    from novel_workbench.state_service import StateService

    return StateService(repository)


def make_creation_service(repository, state_service=None):
    from novel_workbench.service import CreationService, DeterministicModelAdapter

    return CreationService(
        repository, DeterministicModelAdapter(), state_service=state_service
    )


def make_project(repository):
    return repository.create_project(title="烬海回声", premise="", genre="悬疑")


def make_blueprint(repository, project_id):
    from novel_workbench.models import BlueprintChapterPlan, BlueprintCharacter

    candidate = repository.create_blueprint_candidate(
        project_id=project_id,
        premise="一艘失踪三年的科考船突然向港口发送调查员的私人记忆。",
        characters=[BlueprintCharacter(name="沈砚", role="调查员", summary="")],
        world_rules=("近未来科技设定，潮汐信号服从已知物理规律",),
        chapter_plans=[BlueprintChapterPlan(number=1, title="陌生的呼叫", summary="")],
        source_text="前提：测试蓝图。",
        source_format="plain_text",
    )
    return repository.accept_blueprint_candidate(candidate.id)


def table_count(repository, table) -> int:
    with sqlite3.connect(repository.database.path) as connection:
        return connection.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]


# ---------------------------------------------------------------------------
# Structured extraction（结构化提取）
# ---------------------------------------------------------------------------


def test_extractor_is_structured_deterministic_and_inherits_previous(repository):
    from novel_workbench.state_service import (
        DEFAULT_CHARACTER_REGISTRY,
        StructuredNarrativeStateExtractor,
    )

    extractor = StructuredNarrativeStateExtractor()
    canon = (
        "沈砚站在港口，据说十年前那艘科考船就是在这一带失踪的。\n"
        "林见鹿留下了线索，调查还没有结束。\n"
        "沈砚隐约预感，风暴即将到来。"
    )

    first = extractor.extract(
        canon=canon, previous_state=None, character_names=("沈砚", "林见鹿")
    )
    second = extractor.extract(
        canon=canon, previous_state=None, character_names=("沈砚", "林见鹿")
    )

    assert first == second  # deterministic
    assert [c["name"] for c in first["characters"]] == ["沈砚", "林见鹿"]
    assert first["characters"][0]["knowledge"] == "沈砚隐约预感，风暴即将到来。"
    assert first["characters"][1]["knowledge"] == "林见鹿留下了线索，调查还没有结束。"
    assert first["world_facts"] == ["沈砚站在港口，据说十年前那艘科考船就是在这一带失踪的"]
    assert first["plot_threads"] == [
        "沈砚站在港口，据说十年前那艘科考船就是在这一带失踪的",
        "林见鹿留下了线索，调查还没有结束",
    ]
    assert first["foreshadows"] == [
        # 林见鹿留下了线索 hits the FORESHADOW marker 留下.
        "林见鹿留下了线索，调查还没有结束",
        "沈砚隐约预感，风暴即将到来",
    ]

    # Unmentioned names inherit knowledge from the previous state.
    previous = {
        "characters": [
            {"name": "周循", "knowledge": "周循在上一章留下了一枚暗号。"},
            {"name": "沈砚", "knowledge": "沈砚来自雾港。"},
        ],
        "world_facts": ["据说海面上有旧坐标。"],
        "plot_threads": ["线索指向沉船坐标。"],
        "foreshadows": [],
    }
    inherited = extractor.extract(
        canon="林见鹿的调查没有进展。",
        previous_state=previous,
        character_names=("沈砚", "周循", "林见鹿"),
    )
    by_name = {c["name"]: c["knowledge"] for c in inherited["characters"]}
    assert by_name["沈砚"] == "沈砚来自雾港。"
    assert by_name["周循"] == "周循在上一章留下了一枚暗号。"
    assert by_name["林见鹿"] == "林见鹿的调查没有进展。"
    assert inherited["world_facts"] == ["据说海面上有旧坐标。"]
    assert inherited["plot_threads"] == ["线索指向沉船坐标。", "林见鹿的调查没有进展"]
    assert inherited["foreshadows"] == []

    # Empty character_names falls back to the default registry; an empty
    # canon returns empty structure lists while characters still inherit.
    default = extractor.extract(canon="", previous_state=None, character_names=())
    assert [c["name"] for c in default["characters"]] == list(DEFAULT_CHARACTER_REGISTRY)
    assert default["world_facts"] == []
    assert default["plot_threads"] == []
    assert default["foreshadows"] == []

    empty_previous = extractor.extract(
        canon="", previous_state=previous, character_names=("沈砚",)
    )
    assert empty_previous["characters"][0]["knowledge"] == "沈砚来自雾港。"
    assert empty_previous["world_facts"] == []


# ---------------------------------------------------------------------------
# Candidate generation / reuse across the chapter pipeline
# ---------------------------------------------------------------------------


def test_accept_generates_pending_state_candidate_with_audit(repository):
    state_service = make_state_service(repository)
    service = make_creation_service(repository, state_service)
    project = make_project(repository)
    chapter = project.chapters[0]

    candidate = service.generate_candidate(chapter.id, "推进未知威胁")
    result = service.accept_candidate(candidate.id)

    state_candidate = result.state_candidate
    assert state_candidate is not None
    assert state_candidate.status == "pending"
    assert state_candidate.source_commit_id == result.commit.id
    assert state_candidate.chapter_revision == result.chapter.revision == 1
    assert state_candidate.project_id == project.id
    assert state_candidate.chapter_id == chapter.id
    assert set(state_candidate.state.keys()) == {
        "characters",
        "world_facts",
        "plot_threads",
        "foreshadows",
    }


def test_manual_regenerate_commit_reference_and_missing_chapter(repository):
    from novel_workbench.repository import RepositoryNotFoundError

    state_service = make_state_service(repository)
    service = make_creation_service(repository, state_service)
    project = make_project(repository)
    chapter = project.chapters[0]

    # No commit yet and empty canon: allowed, with no commit reference.
    first = state_service.generate_candidate_for_chapter(chapter.id)
    assert first.source_commit_id is None
    assert first.chapter_revision == 0

    candidate = service.generate_candidate(chapter.id, "推进未知威胁")
    result = service.accept_candidate(candidate.id)

    # The commit matches the chapter revision, so it is recorded.
    after_accept = state_service.generate_candidate_for_chapter(chapter.id)
    assert after_accept.source_commit_id == result.commit.id
    assert after_accept.chapter_revision == 1

    # Editing the chapter afterwards orphans the commit reference.
    repository.update_chapter(
        chapter.id, title="雾港来信", canon_text="新正文", expected_revision=1
    )
    after_edit = state_service.generate_candidate_for_chapter(chapter.id)
    assert after_edit.source_commit_id is None
    assert after_edit.chapter_revision == 2

    with pytest.raises(RepositoryNotFoundError):
        state_service.generate_candidate_for_chapter("no-such-chapter")


def test_exploding_state_extractor_never_fails_accept_and_leaves_zero_rows(
    repository,
):
    from novel_workbench.state_service import StateService

    class ExplodingExtractor:
        def extract(self, *, canon, previous_state, character_names):
            raise RuntimeError("state extraction exploded")

    state_service = StateService(repository, extractor=ExplodingExtractor())
    service = make_creation_service(repository, state_service)
    project = make_project(repository)
    chapter = project.chapters[0]
    candidate = service.generate_candidate(chapter.id, "推进未知威胁")

    result = service.accept_candidate(candidate.id)

    # The accept itself still succeeds: state derivation is best-effort.
    assert result.state_candidate is None
    assert result.chapter.revision == 1
    assert repository.get_candidate(candidate.id).status == "accepted"
    assert table_count(repository, "state_candidates") == 0
    assert table_count(repository, "applied_states") == 0


# ---------------------------------------------------------------------------
# Apply / versioning / reject
# ---------------------------------------------------------------------------


def test_apply_state_version_audit_and_single_row(repository):
    state_service = make_state_service(repository)
    service = make_creation_service(repository, state_service)
    project = make_project(repository)
    chapter = project.chapters[0]

    candidate = service.generate_candidate(chapter.id, "推进未知威胁")
    first = service.accept_candidate(candidate.id)

    applied = state_service.accept_state_candidate(
        first.state_candidate.id
    ).applied_state
    assert applied.version == 1
    assert applied.source_candidate_id == first.state_candidate.id
    assert applied.source_chapter_id == chapter.id
    assert applied.source_chapter_revision == 1
    assert applied.source_commit_id == first.commit.id
    assert applied.created_at == applied.updated_at
    assert applied.state == first.state_candidate.state

    # A second chapter applies again: version bumps, still a single row.
    chapter_two = repository.create_chapter(project.id)
    second_candidate = service.generate_candidate(chapter_two.id, "推进未知威胁")
    second = service.accept_candidate(second_candidate.id)
    state_service.accept_state_candidate(second.state_candidate.id)

    reloaded = state_service.get_applied_state(project.id)
    assert reloaded is not None
    assert reloaded.version == 2
    assert reloaded.source_chapter_id == chapter_two.id
    assert reloaded.source_chapter_revision == 1
    assert table_count(repository, "applied_states") == 1


def test_reject_no_applied_pollution_and_action_conflicts(repository):
    from novel_workbench.state_service import StateCandidateStateError

    state_service = make_state_service(repository)
    service = make_creation_service(repository, state_service)
    project = make_project(repository)
    chapter = project.chapters[0]

    candidate = service.generate_candidate(chapter.id, "推进未知威胁")
    result = service.accept_candidate(candidate.id)

    rejected = state_service.reject_state_candidate(result.state_candidate.id)
    assert rejected.status == "rejected"
    assert rejected.accepted_at is None
    assert state_service.get_applied_state(project.id) is None

    with pytest.raises(StateCandidateStateError) as caught:
        state_service.accept_state_candidate(result.state_candidate.id)
    assert caught.value.candidate_id == result.state_candidate.id
    assert caught.value.status == "rejected"

    # A fresh candidate that gets accepted cannot be accepted again.
    fresh = repository.create_state_candidate(
        project_id=project.id,
        chapter_id=chapter.id,
        chapter_revision=1,
        source_commit_id=None,
        state={},
    )
    accepted = state_service.accept_state_candidate(fresh.id)
    assert accepted.applied_state.version == 1

    with pytest.raises(StateCandidateStateError) as second_caught:
        state_service.accept_state_candidate(fresh.id)
    assert second_caught.value.status == "accepted"


# ---------------------------------------------------------------------------
# Continuity context assembly
# ---------------------------------------------------------------------------


def test_edited_source_chapter_marks_state_stale(repository):
    state_service = make_state_service(repository)
    service = make_creation_service(repository, state_service)
    project = make_project(repository)
    chapter = project.chapters[0]

    candidate = service.generate_candidate(chapter.id, "推进未知威胁")
    result = service.accept_candidate(candidate.id)
    state_service.accept_state_candidate(result.state_candidate.id)

    before = state_service.build_continuity_context(
        chapter=repository.get_chapter(chapter.id)
    )
    assert "【叙事状态】" in before

    repository.update_chapter(
        chapter.id, title="雾港来信", canon_text="作者改写正文", expected_revision=1
    )
    after = state_service.build_continuity_context(
        chapter=repository.get_chapter(chapter.id)
    )
    assert "【叙事状态】" not in after


def test_instruction_contains_blueprint_state_and_prev_chapter(repository):
    state_service = make_state_service(repository)
    service = make_creation_service(repository, state_service)
    project = make_project(repository)
    chapter = project.chapters[0]
    make_blueprint(repository, project.id)

    candidate = service.generate_candidate(chapter.id, "推进未知威胁")
    result = service.accept_candidate(candidate.id)
    state_service.accept_state_candidate(result.state_candidate.id)

    chapter_two = repository.create_chapter(project.id)
    second = service.generate_candidate(chapter_two.id, "推进未知威胁")

    assert "【蓝图】" in second.instruction
    assert "【叙事状态】" in second.instruction
    assert "【前章摘要】第1章：" in second.instruction


def test_baseline_instruction_without_blueprint_or_state_is_byte_identical(
    repository,
):
    state_service = make_state_service(repository)
    service = make_creation_service(repository, state_service)
    project = make_project(repository)
    chapter = project.chapters[0]

    candidate = service.generate_candidate(chapter.id, "开局")

    assert candidate.instruction == "开局"
    assert candidate.content == (
        "【AI 续写 · 开局】\n"
        "雾里的广播再次响起，短促的杂音之后，有人准确叫出了他的名字。"
        "沈砚没有回头，只把那串陌生坐标记进了腕表。"
    )


def test_chapter_three_uses_chapter_one_state_without_prev_summary(repository):
    state_service = make_state_service(repository)
    service = make_creation_service(repository, state_service)
    project = make_project(repository)
    chapter = project.chapters[0]

    candidate = service.generate_candidate(chapter.id, "推进未知威胁")
    result = service.accept_candidate(candidate.id)
    state_service.accept_state_candidate(result.state_candidate.id)

    repository.create_chapter(project.id)
    chapter_three = repository.create_chapter(project.id)

    context = state_service.build_continuity_context(chapter=chapter_three)

    # Chapter 2 is empty, so only the narrative-state segment is injected.
    assert "【叙事状态】" in context
    assert "【前章摘要】" not in context


def test_state_data_is_isolated_between_projects(repository):
    project_a = make_project(repository)
    project_b = make_project(repository)
    state_service = make_state_service(repository)

    first = repository.create_state_candidate(
        project_id=project_a.id,
        chapter_id=project_a.chapters[0].id,
        chapter_revision=0,
        source_commit_id=None,
        state={},
    )
    second = repository.create_state_candidate(
        project_id=project_a.id,
        chapter_id=project_a.chapters[0].id,
        chapter_revision=0,
        source_commit_id=None,
        state={},
    )
    b_only = repository.create_state_candidate(
        project_id=project_b.id,
        chapter_id=project_b.chapters[0].id,
        chapter_revision=0,
        source_commit_id=None,
        state={},
    )

    assert [c.id for c in state_service.list_state_candidates(project_a.id)] == [
        second.id,
        first.id,
    ]
    assert [c.id for c in state_service.list_state_candidates(project_b.id)] == [
        b_only.id
    ]

    state_service.accept_state_candidate(first.id)
    assert state_service.get_applied_state(project_a.id) is not None
    assert state_service.get_applied_state(project_b.id) is None
    assert (
        state_service.build_continuity_context(chapter=project_b.chapters[0]) == ""
    )


# ---------------------------------------------------------------------------
# Cost bounds
# ---------------------------------------------------------------------------


def test_prev_chapter_excerpt_is_capped(repository):
    from novel_workbench.state_service import PREV_CHAPTER_EXCERPT_CHARS

    state_service = make_state_service(repository)
    project = make_project(repository)
    chapter_one = project.chapters[0]
    repository.update_chapter(
        chapter_one.id,
        title="雾港来信",
        canon_text="长" * 5000,
        expected_revision=0,
    )
    chapter_two = repository.create_chapter(project.id)

    context = state_service.build_continuity_context(chapter=chapter_two)

    segment = context[context.index("【前章摘要】") :]
    assert segment.startswith("【前章摘要】第1章：")
    assert "…" in segment
    assert segment.endswith("长" * 4000)
    assert len(segment) <= len("【前章摘要】第1章：") + 1 + PREV_CHAPTER_EXCERPT_CHARS


def test_state_context_is_bounded_when_overflowing(repository):
    from novel_workbench.state_service import STATE_CONTEXT_CHARS

    state_service = make_state_service(repository)
    project = make_project(repository)
    chapter = project.chapters[0]

    candidate = repository.create_state_candidate(
        project_id=project.id,
        chapter_id=chapter.id,
        chapter_revision=0,
        source_commit_id=None,
        state={
            "characters": [],
            "world_facts": ["巨大" * 3000],
            "plot_threads": [],
            "foreshadows": [],
        },
    )
    repository.accept_state_candidate(candidate.id)

    context = state_service.build_continuity_context(chapter=chapter)

    assert "【叙事状态】" in context
    assert context.endswith("…")
    assert len(context) <= STATE_CONTEXT_CHARS + 1


# ---------------------------------------------------------------------------
# Restart recovery
# ---------------------------------------------------------------------------


def test_applied_and_candidates_survive_repository_restart(tmp_path):
    from novel_workbench.repository import NovelRepository

    database_path = tmp_path / "state.db"
    first_repo = NovelRepository(database_path)
    state_service = make_state_service(first_repo)
    service = make_creation_service(first_repo, state_service)
    project = make_project(first_repo)
    chapter = project.chapters[0]

    candidate = service.generate_candidate(chapter.id, "推进未知威胁")
    result = service.accept_candidate(candidate.id)
    state_service.accept_state_candidate(result.state_candidate.id)

    second_repo = NovelRepository(database_path)
    reloaded_applied = second_repo.get_applied_state(project.id)
    reloaded_candidates = list(second_repo.list_state_candidates(project.id))

    assert reloaded_applied is not None
    assert reloaded_applied.version == 1
    assert reloaded_applied.state == result.state_candidate.state
    assert len(reloaded_candidates) == 1
    assert reloaded_candidates[0].id == result.state_candidate.id
    assert reloaded_candidates[0].status == "accepted"


# ---------------------------------------------------------------------------
# Canonical dependency fingerprint（传递性 stale）
# ---------------------------------------------------------------------------


def test_state_rows_carry_stable_canon_fingerprint(repository):
    state_service = make_state_service(repository)
    service = make_creation_service(repository, state_service)
    project = make_project(repository)
    chapter_one = project.chapters[0]

    candidate = service.generate_candidate(chapter_one.id, "推进未知威胁")
    result = service.accept_candidate(candidate.id)
    assert result.state_candidate.canon_fingerprint == ((chapter_one.id, 1),)

    state_service.accept_state_candidate(result.state_candidate.id)
    applied = state_service.get_applied_state(project.id)
    assert applied is not None
    assert applied.canon_fingerprint == ((chapter_one.id, 1),)

    # Chapter two's state depends on chapter one too: the fingerprint carries
    # every Canon chapter up to the source chapter, not just the source one.
    chapter_two = repository.create_chapter(project.id)
    second = service.generate_candidate(chapter_two.id, "推进未知威胁")
    two_result = service.accept_candidate(second.id)
    assert two_result.state_candidate.canon_fingerprint == (
        (chapter_one.id, 1),
        (chapter_two.id, 1),
    )
    state_service.accept_state_candidate(two_result.state_candidate.id)
    reloaded = state_service.get_applied_state(project.id)
    assert reloaded is not None
    assert reloaded.canon_fingerprint == ((chapter_one.id, 1), (chapter_two.id, 1))


def test_transitive_stale_after_editing_earlier_chapter(repository):
    from novel_workbench.state_service import StaleStateCandidateError

    state_service = make_state_service(repository)
    service = make_creation_service(repository, state_service)
    project = make_project(repository)
    chapter_one = project.chapters[0]

    first = service.generate_candidate(chapter_one.id, "推进未知威胁")
    one_result = service.accept_candidate(first.id)
    state_service.accept_state_candidate(one_result.state_candidate.id)

    chapter_two = repository.create_chapter(project.id)
    second = service.generate_candidate(chapter_two.id, "推进未知威胁")
    two_result = service.accept_candidate(second.id)
    state_service.accept_state_candidate(two_result.state_candidate.id)

    # A pending snapshot of chapter two, generated while Canon is unchanged.
    pending = state_service.generate_candidate_for_chapter(chapter_two.id)
    assert pending.status == "pending"

    # Editing chapter one — *earlier* than the state's source chapter — makes
    # every dependent state transitively stale.
    repository.update_chapter(
        chapter_one.id,
        title="雾港来信",
        canon_text="作者改写第一章",
        expected_revision=1,
    )
    chapter_three = repository.create_chapter(project.id)

    applied = state_service.get_applied_state(project.id)
    assert applied is not None
    assert state_service.applied_state_is_stale(applied) is True

    # The stale state must not enter the next chapter's context; the raw
    # previous-chapter excerpt stays (it is current Canon, not derived state).
    # Note: chapter two's canon predates the edit and embeds an older
    # 叙事状态 v1 header from its own generation prompt, so the assertion is
    # on the *current* applied version (v2), which must not be injected.
    context = state_service.build_continuity_context(chapter=chapter_three)
    assert "【叙事状态】v2" not in context
    assert "【前章摘要】第2章：" in context

    # Applying a candidate whose fingerprint predates the edit is refused and
    # the candidate remains pending (rollback, zero pollution).
    with pytest.raises(StaleStateCandidateError) as caught:
        state_service.accept_state_candidate(pending.id)
    assert caught.value.candidate_id == pending.id
    assert state_service.list_state_candidates(project.id)[0].status == "pending"


def test_transitive_state_is_fresh_when_canon_unchanged(repository):
    state_service = make_state_service(repository)
    service = make_creation_service(repository, state_service)
    project = make_project(repository)
    chapter_one = project.chapters[0]

    first = service.generate_candidate(chapter_one.id, "推进未知威胁")
    one_result = service.accept_candidate(first.id)
    state_service.accept_state_candidate(one_result.state_candidate.id)

    chapter_two = repository.create_chapter(project.id)
    second = service.generate_candidate(chapter_two.id, "推进未知威胁")
    two_result = service.accept_candidate(second.id)
    state_service.accept_state_candidate(two_result.state_candidate.id)

    # Nothing changed: the chapter-two state stays fresh, its snapshot is
    # accepted, and the applied state advances to version 3.
    pending = state_service.generate_candidate_for_chapter(chapter_two.id)
    applied = state_service.get_applied_state(project.id)
    assert applied is not None
    assert state_service.applied_state_is_stale(applied) is False

    accepted = state_service.accept_state_candidate(pending.id)
    assert accepted.applied_state.version == 3
    assert state_service.applied_state_is_stale(accepted.applied_state) is False


def test_fingerprint_survives_restart_and_stays_authoritative(tmp_path):
    from novel_workbench.repository import NovelRepository

    database_path = tmp_path / "state-restart.db"
    first_repo = NovelRepository(database_path)
    state_service = make_state_service(first_repo)
    service = make_creation_service(first_repo, state_service)
    project = make_project(first_repo)
    chapter = project.chapters[0]

    candidate = service.generate_candidate(chapter.id, "推进未知威胁")
    result = service.accept_candidate(candidate.id)
    applied_first = state_service.accept_state_candidate(
        result.state_candidate.id
    ).applied_state

    # Restart: the stored fingerprint is restored with the state, and the
    # freshness decision over the untouched database is unchanged.
    second_repo = NovelRepository(database_path)
    reloaded = second_repo.get_applied_state(project.id)
    assert reloaded is not None
    assert reloaded.canon_fingerprint == applied_first.canon_fingerprint
    restarted_service = make_state_service(second_repo)
    assert restarted_service.applied_state_is_stale(reloaded) is False

    # After the restart, editing the source chapter still marks it stale.
    second_repo.update_chapter(
        chapter.id, title="雾港来信", canon_text="改写", expected_revision=1
    )
    edited_back = restarted_service.get_applied_state(project.id)
    assert restarted_service.applied_state_is_stale(edited_back) is True