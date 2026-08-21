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


def test_create_chapter_advances_number_per_project(repository):
    first = repository.create_project(title="烬海回声", premise="", genre="")
    second = repository.create_project(title="另一本", premise="", genre="")

    chapter_two = repository.create_chapter(first.id)
    chapter_three = repository.create_chapter(first.id)
    second_two = repository.create_chapter(second.id)

    assert chapter_two.project_id == first.id
    assert chapter_two.number == 2
    assert chapter_two.title == "未命名章节"
    assert chapter_two.canon_text == ""
    assert chapter_two.revision == 0
    assert chapter_three.number == 3
    # Numbering is scoped to the project: the second project also starts at 2.
    assert second_two.number == 2

    loaded = repository.get_project(first.id)
    assert [item.number for item in loaded.chapters] == [1, 2, 3]
    numbers_roundtrip = repository.get_project(second.id)
    assert [item.number for item in numbers_roundtrip.chapters] == [1, 2]


def test_chapter_numbers_persist_across_repository_restart(tmp_path):
    from novel_workbench.repository import NovelRepository

    database_path = tmp_path / "restart.db"

    first_repo = NovelRepository(database_path)
    project = first_repo.create_project(title="烬海回声", premise="", genre="")
    first_repo.create_chapter(project.id)
    first_repo.create_chapter(project.id)

    restarted_repo = NovelRepository(database_path)
    reloaded = restarted_repo.get_project(project.id)
    fresh = restarted_repo.create_chapter(project.id)

    assert [item.number for item in reloaded.chapters] == [1, 2, 3]
    # The next number after restart continues, not resets.
    assert fresh.number == 4


def test_create_chapter_with_missing_project_raises_not_found(repository):
    from novel_workbench.repository import RepositoryNotFoundError

    try:
        repository.create_chapter("no-such-project")
    except RepositoryNotFoundError:
        pass
    else:
        raise AssertionError("missing project must raise RepositoryNotFoundError")


def test_create_chapter_serializes_concurrent_creation(repository):
    from threading import Barrier, Thread

    project = repository.create_project(title="并发创建", premise="", genre="")
    workers = 4
    barrier = Barrier(workers)
    created = []
    errors = []

    def worker() -> None:
        try:
            # Release all threads at once so the MAX(number) read and the
            # insert race; the IMMEDIATE write transaction must serialize
            # them instead of one failing on UNIQUE(project_id, number).
            barrier.wait()
            created.append(repository.create_chapter(project.id))
        except Exception as error:  # pragma: no cover - failure path
            errors.append(error)

    threads = [Thread(target=worker) for _ in range(workers)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert errors == []
    loaded = repository.get_project(project.id)
    assert [item.number for item in loaded.chapters] == [1, 2, 3, 4, 5]
    assert sorted(chapter.number for chapter in created) == [2, 3, 4, 5]
