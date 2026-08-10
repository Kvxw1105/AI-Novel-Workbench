from __future__ import annotations


def test_create_project_persists_first_chapter(repository):
    project = repository.create_project(
        title="烬海回声",
        premise="失踪科考船发送调查员的私人记忆",
        genre="近未来悬疑",
    )

    loaded = repository.get_project(project.id)

    assert loaded is not None
    assert loaded.title == "烬海回声"
    assert loaded.premise == "失踪科考船发送调查员的私人记忆"
    assert loaded.genre == "近未来悬疑"
    assert len(loaded.chapters) == 1
    assert loaded.chapters[0].number == 1
    assert loaded.chapters[0].title == "未命名章节"
    assert loaded.chapters[0].canon_text == ""
    assert loaded.chapters[0].revision == 0


def test_list_projects_returns_newest_project_first(repository):
    first = repository.create_project(title="第一本", premise="", genre="")
    second = repository.create_project(title="第二本", premise="", genre="")

    projects = repository.list_projects()

    assert [project.id for project in projects] == [second.id, first.id]


def test_update_chapter_rejects_stale_revision(repository):
    from novel_workbench.repository import StaleRevisionError

    project = repository.create_project(title="烬海回声", premise="", genre="")
    chapter = project.chapters[0]
    updated = repository.update_chapter(
        chapter.id,
        title="雾港来信",
        canon_text="第一版正文",
        expected_revision=0,
    )

    assert updated.revision == 1

    try:
        repository.update_chapter(
            chapter.id,
            title="过期修改",
            canon_text="覆盖正文",
            expected_revision=0,
        )
    except StaleRevisionError as error:
        assert error.expected_revision == 0
        assert error.actual_revision == 1
    else:
        raise AssertionError("stale revision must be rejected")
