from __future__ import annotations

import pytest


def make_service(repository):
    from novel_workbench.service import CreationService, DeterministicModelAdapter

    return CreationService(repository, DeterministicModelAdapter())


def test_generated_candidate_does_not_change_canon(repository):
    project = repository.create_project(
        title="烬海回声",
        premise="失踪科考船发送调查员的私人记忆",
        genre="近未来悬疑",
    )
    chapter = project.chapters[0]
    service = make_service(repository)

    candidate = service.generate_candidate(chapter.id, "推进未知威胁")

    assert candidate.status == "pending"
    assert candidate.source_revision == 0
    assert candidate.instruction == "推进未知威胁"
    assert "推进未知威胁" in candidate.content
    assert repository.get_chapter(chapter.id).canon_text == ""


def test_accept_candidate_commits_canon_and_state_atomically(repository):
    project = repository.create_project(
        title="烬海回声",
        premise="失踪科考船发送调查员的私人记忆",
        genre="近未来悬疑",
    )
    chapter = project.chapters[0]
    service = make_service(repository)
    candidate = service.generate_candidate(chapter.id, "推进未知威胁")

    result = service.accept_candidate(candidate.id)

    loaded_chapter = repository.get_chapter(chapter.id)
    loaded_candidate = repository.get_candidate(candidate.id)
    assert loaded_chapter.canon_text == candidate.content
    assert loaded_chapter.revision == 1
    assert loaded_candidate.status == "accepted"
    assert result.commit.rollback_text == ""
    assert result.commit.chapter_revision == 1
    assert result.state_snapshot.chapter_revision == 1
    assert result.state_snapshot.state["word_count"] > 0
    assert result.state_snapshot.state["introduced_facts"]


def test_accept_rejects_candidate_from_stale_chapter_revision(repository):
    from novel_workbench.service import StaleCandidateError

    project = repository.create_project(title="烬海回声", premise="", genre="悬疑")
    chapter = project.chapters[0]
    service = make_service(repository)
    candidate = service.generate_candidate(chapter.id, "推进未知威胁")
    repository.update_chapter(
        chapter.id,
        title="雾港来信",
        canon_text="作者先写下的新正文",
        expected_revision=0,
    )

    with pytest.raises(StaleCandidateError) as caught:
        service.accept_candidate(candidate.id)

    assert caught.value.candidate_revision == 0
    assert caught.value.chapter_revision == 1
    assert repository.get_candidate(candidate.id).status == "pending"
    assert repository.get_chapter(chapter.id).canon_text == "作者先写下的新正文"


def test_state_extraction_failure_rolls_back_entire_accept(repository):
    from novel_workbench.service import CreationService, DeterministicModelAdapter

    class ExplodingStateExtractor:
        def extract(self, *, chapter, candidate):
            raise RuntimeError("state extraction failed")

    project = repository.create_project(title="烬海回声", premise="", genre="悬疑")
    chapter = project.chapters[0]
    service = CreationService(
        repository,
        DeterministicModelAdapter(),
        state_extractor=ExplodingStateExtractor(),
    )
    candidate = service.generate_candidate(chapter.id, "推进未知威胁")

    with pytest.raises(RuntimeError, match="state extraction failed"):
        service.accept_candidate(candidate.id)

    assert repository.get_candidate(candidate.id).status == "pending"
    assert repository.get_chapter(chapter.id).revision == 0
    assert repository.list_commits(chapter.id) == ()
