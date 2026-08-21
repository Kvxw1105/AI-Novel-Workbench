import { describe, expect, it } from 'vitest'

import type {
  AcceptResult,
  AppliedState,
  Blueprint,
  BlueprintAcceptResult,
  BlueprintCandidate,
  Candidate,
  CandidateBatch,
  Chapter,
  GeneratorCandidate,
  NarrativeState,
  Project,
  StateCandidate,
} from './api/types'
import type { WorkspaceAction, WorkspaceState } from './workspaceState'
import {
  createNextChapterFlow,
  diffNarrativeState,
  initialWorkspaceState,
  isAppliedStateStale,
  switchChapterFlow,
  workspaceReducer,
} from './workspaceState'


const project: Project = {
  id: 'project-1',
  title: '烬海回声',
  premise: '失踪科考船发送私人记忆',
  genre: '近未来悬疑',
  created_at: '2026-08-10T00:00:00Z',
  updated_at: '2026-08-10T00:00:00Z',
  chapters: [{
    id: 'chapter-1',
    project_id: 'project-1',
    number: 1,
    title: '雾港来信',
    canon_text: '作者正文',
    revision: 2,
    created_at: '2026-08-10T00:00:00Z',
    updated_at: '2026-08-10T00:00:00Z',
  }],
}


const candidate: Candidate = {
  id: 'candidate-1',
  chapter_id: 'chapter-1',
  instruction: '推进未知威胁',
  content: '作者正文\n\n雾里的广播再次响起。',
  source_revision: 2,
  status: 'pending',
  created_at: '2026-08-10T00:01:00Z',
  accepted_at: null,
}


const blueprintCandidate: BlueprintCandidate = {
  id: 'blueprint-candidate-1',
  project_id: 'project-1',
  premise: '一艘失踪三年的科考船，突然开始向港口发送私人记忆。',
  characters: [{ name: '沈砚', role: '主角', summary: '负责接收记忆的调查员。' }],
  world_rules: ['记忆无法伪造'],
  chapter_plans: [{ number: 1, title: '雾港来信', summary: '第一封信抵达港口。' }],
  source_text: '# 烬海回声',
  source_format: 'markdown',
  status: 'pending',
  created_at: '2026-08-10T00:01:00Z',
  accepted_at: null,
}


const blueprint: Blueprint = {
  id: 'blueprint-1',
  project_id: 'project-1',
  revision: 1,
  premise: blueprintCandidate.premise,
  characters: blueprintCandidate.characters,
  world_rules: blueprintCandidate.world_rules,
  chapter_plans: blueprintCandidate.chapter_plans,
  source_text: blueprintCandidate.source_text,
  source_format: blueprintCandidate.source_format,
  candidate_id: 'blueprint-candidate-1',
  created_at: '2026-08-10T00:02:00Z',
  updated_at: '2026-08-10T00:02:00Z',
}


describe('workspace state', () => {
  it('restores the latest narrative state with a reopened project', () => {
    const snapshot = {
      id: 'state-1', project_id: 'project-1', chapter_id: 'chapter-1',
      chapter_revision: 2, created_at: '2026-08-10T00:02:00Z',
      state: { chapter_revision: 2, word_count: 111, active_characters: [], introduced_facts: ['广播再次响起'] },
    }

    const selected = workspaceReducer(initialWorkspaceState, {
      type: 'projectSelected', project, stateSnapshot: snapshot,
    })

    expect(selected.lastStateSnapshot).toEqual(snapshot)
  })

  it('selects a persisted project and opens its Canon text', () => {
    const loaded = workspaceReducer(initialWorkspaceState, {
      type: 'projectsLoaded',
      projects: [project],
    })
    const selected = workspaceReducer(loaded, { type: 'projectSelected', project })

    expect(selected.activeProject?.id).toBe('project-1')
    expect(selected.draftText).toBe('作者正文')
    expect(selected.dirty).toBe(false)
  })

  it('keeps a generated candidate separate from Canon', () => {
    const selected = workspaceReducer(initialWorkspaceState, {
      type: 'projectSelected',
      project,
    })
    const generated = workspaceReducer(selected, {
      type: 'candidateGenerated',
      candidate,
    })

    expect(generated.pendingCandidate?.content).toContain('雾里的广播')
    expect(generated.activeProject?.chapters[0].canon_text).toBe('作者正文')
    expect(generated.draftText).toBe('作者正文')
  })

  it('updates Canon only after candidate acceptance', () => {
    const selected = workspaceReducer(initialWorkspaceState, {
      type: 'projectSelected',
      project,
    })
    const generated = workspaceReducer(selected, {
      type: 'candidateGenerated',
      candidate,
    })
    const result: AcceptResult = {
      chapter: { ...project.chapters[0], canon_text: candidate.content, revision: 3 },
      candidate: { ...candidate, status: 'accepted', accepted_at: '2026-08-10T00:02:00Z' },
      commit: {
        id: 'commit-1', chapter_id: 'chapter-1', candidate_id: 'candidate-1',
        chapter_revision: 3, rollback_text: '作者正文', committed_text: candidate.content,
        created_at: '2026-08-10T00:02:00Z',
      },
      state_snapshot: {
        id: 'state-1', project_id: 'project-1', chapter_id: 'chapter-1',
        chapter_revision: 3, created_at: '2026-08-10T00:02:00Z',
        state: { chapter_revision: 3, word_count: 18, active_characters: ['沈砚'], introduced_facts: ['广播再次响起'] },
      },
      state_candidate: null,
    }

    const accepted = workspaceReducer(generated, { type: 'candidateAccepted', result })

    expect(accepted.activeProject?.chapters[0].canon_text).toBe(candidate.content)
    expect(accepted.activeProject?.chapters[0].revision).toBe(3)
    expect(accepted.draftText).toBe(candidate.content)
    expect(accepted.pendingCandidate).toBeNull()
    expect(accepted.lastStateSnapshot?.chapter_revision).toBe(3)
  })

  it('tracks local edits until the matching revision is saved', () => {
    const selected = workspaceReducer(initialWorkspaceState, {
      type: 'projectSelected',
      project,
    })
    const edited = workspaceReducer(selected, {
      type: 'draftChanged',
      text: '作者修改后的正文',
    })
    const saved = workspaceReducer(edited, {
      type: 'chapterSaved',
      chapter: { ...project.chapters[0], canon_text: '作者修改后的正文', revision: 3 },
    })

    expect(edited.dirty).toBe(true)
    expect(saved.dirty).toBe(false)
    expect(saved.activeProject?.chapters[0].revision).toBe(3)
    expect(saved.draftText).toBe('作者修改后的正文')
  })

  it('does not overwrite newer typing when an older save response arrives', () => {
    const selected = workspaceReducer(initialWorkspaceState, {
      type: 'projectSelected',
      project,
    })
    const firstEdit = workspaceReducer(selected, {
      type: 'draftChanged',
      text: '先发送保存的正文',
    })
    const newerEdit = workspaceReducer(firstEdit, {
      type: 'draftChanged',
      text: '保存途中继续输入的新正文',
    })

    const saved = workspaceReducer(newerEdit, {
      type: 'chapterSaved',
      chapter: { ...project.chapters[0], canon_text: '先发送保存的正文', revision: 3 },
      savedText: '先发送保存的正文',
    })

    expect(saved.draftText).toBe('保存途中继续输入的新正文')
    expect(saved.dirty).toBe(true)
    expect(saved.activeProject?.chapters[0].revision).toBe(3)
  })

  describe('multi-chapter switching', () => {
    const chapterTwo: Project['chapters'][number] = {
      id: 'chapter-2',
      project_id: 'project-1',
      number: 2,
      title: '第二章',
      canon_text: '第二章正文',
      revision: 1,
      created_at: '2026-08-10T00:10:00Z',
      updated_at: '2026-08-10T00:10:00Z',
    }
    const twoChapterProject: Project = {
      ...project,
      chapters: [project.chapters[0], chapterTwo],
    }

    function openTwoChapter(): WorkspaceState {
      return workspaceReducer(initialWorkspaceState, {
        type: 'projectSelected',
        project: twoChapterProject,
      })
    }

    it('defaults to the first chapter and tracks the active one', () => {
      const opened = openTwoChapter()

      expect(opened.activeChapterId).toBe('chapter-1')
      expect(opened.draftText).toBe('作者正文')
    })

    it('switches to another chapter and loads its Canon, resetting candidate state', () => {
      const opened = openTwoChapter()
      const withCandidate = workspaceReducer(opened, {
        type: 'candidateGenerated',
        candidate: { ...candidate, chapter_id: 'chapter-1' },
      })
      expect(withCandidate.pendingCandidate).not.toBeNull()

      const switched = workspaceReducer(withCandidate, {
        type: 'chapterSelected',
        chapterId: 'chapter-2',
      })

      expect(switched.activeChapterId).toBe('chapter-2')
      expect(switched.draftText).toBe('第二章正文')
      expect(switched.dirty).toBe(false)
      expect(switched.pendingCandidate).toBeNull()
    })

    it('creates the next chapter, appends it and opens it empty', () => {
      const opened = openTwoChapter()
      const created = workspaceReducer(opened, {
        type: 'chapterCreated',
        chapter: {
          id: 'chapter-3',
          project_id: 'project-1',
          number: 3,
          title: '未命名章节',
          canon_text: '',
          revision: 0,
          created_at: '2026-08-10T00:20:00Z',
          updated_at: '2026-08-10T00:20:00Z',
        },
      })

      expect(created.activeChapterId).toBe('chapter-3')
      expect(created.draftText).toBe('')
      expect(created.dirty).toBe(false)
      expect(created.activeProject?.chapters.map(c => c.number)).toEqual([1, 2, 3])
    })

    it('does not let a delayed save of chapter A overwrite chapter B', () => {
      const opened = openTwoChapter()
      const switched = workspaceReducer(opened, {
        type: 'chapterSelected',
        chapterId: 'chapter-2',
      })
      const typedInB = workspaceReducer(switched, {
        type: 'draftChanged',
        text: '在第二章继续书写',
      })

      // A save of chapter one completes after the user moved to chapter two.
      const result = workspaceReducer(typedInB, {
        type: 'chapterSaved',
        chapter: { ...project.chapters[0], canon_text: '第一章保存后的正文', revision: 3 },
        savedText: '第一章保存后的正文',
      })

      expect(result.activeChapterId).toBe('chapter-2')
      expect(result.draftText).toBe('在第二章继续书写')
      expect(result.dirty).toBe(true)
      expect(result.activeProject?.chapters[1].canon_text).toBe('第二章正文')
      // The library list reflects chapter one's persisted revision.
      expect(result.projects[0].chapters[0].revision).toBe(3)
    })

    it('does not surface a candidate generated for the old chapter after switching', () => {
      const opened = openTwoChapter()
      const switched = workspaceReducer(opened, {
        type: 'chapterSelected',
        chapterId: 'chapter-2',
      })

      const result = workspaceReducer(switched, {
        type: 'candidateGenerated',
        candidate: { ...candidate, chapter_id: 'chapter-1' },
      })

      expect(result.activeChapterId).toBe('chapter-2')
      expect(result.pendingCandidate).toBeNull()
      expect(result.draftText).toBe('第二章正文')
    })

    it('shows a candidate only when it belongs to the active chapter', () => {
      const opened = openTwoChapter()
      const switched = workspaceReducer(opened, {
        type: 'chapterSelected',
        chapterId: 'chapter-2',
      })

      const result = workspaceReducer(switched, {
        type: 'candidateGenerated',
        candidate: { ...candidate, chapter_id: 'chapter-2' },
      })

      expect(result.pendingCandidate?.chapter_id).toBe('chapter-2')
      expect(result.draftText).toBe('第二章正文')
    })

    it('does not overwrite chapter B when an accept for chapter A arrives late', () => {
      const opened = openTwoChapter()
      const switched = workspaceReducer(opened, {
        type: 'chapterSelected',
        chapterId: 'chapter-2',
      })
      const typedInB = workspaceReducer(switched, {
        type: 'draftChanged',
        text: '第二章未保存的草稿',
      })
      const lateAccept: AcceptResult = {
        chapter: { ...project.chapters[0], canon_text: candidate.content, revision: 3 },
        candidate: { ...candidate, status: 'accepted', accepted_at: '2026-08-10T00:05:00Z' },
        commit: {
          id: 'commit-1', chapter_id: 'chapter-1', candidate_id: 'candidate-1',
          chapter_revision: 3, rollback_text: '作者正文', committed_text: candidate.content,
          created_at: '2026-08-10T00:05:00Z',
        },
        state_snapshot: {
          id: 'state-1', project_id: 'project-1', chapter_id: 'chapter-1',
          chapter_revision: 3, created_at: '2026-08-10T00:05:00Z',
          state: { chapter_revision: 3, word_count: 18, active_characters: ['沈砚'], introduced_facts: ['广播再次响起'] },
        },
        state_candidate: null,
      }

      const result = workspaceReducer(typedInB, { type: 'candidateAccepted', result: lateAccept })

      expect(result.activeChapterId).toBe('chapter-2')
      expect(result.draftText).toBe('第二章未保存的草稿')
      expect(result.pendingCandidate).toBeNull()
      // The library chapter one advances, but not the active chapter two.
      expect(result.projects[0].chapters[0].revision).toBe(3)
      expect(result.activeProject?.chapters[1].revision).toBe(1)
    })
  })

  describe('create next chapter flush guard', () => {
    const nextChapter: Chapter = {
      id: 'chapter-2',
      project_id: 'project-1',
      number: 2,
      title: '未命名章节',
      canon_text: '',
      revision: 0,
      created_at: '2026-08-10T00:20:00Z',
      updated_at: '2026-08-10T00:20:00Z',
    }

    it('flushes the dirty draft before creating and opening the next chapter', async () => {
      const events: string[] = []
      const dispatched: WorkspaceAction[] = []
      const result = await createNextChapterFlow(
        'project-1',
        true,
        async () => {
          events.push('save')
          return { ...project.chapters[0], canon_text: '已保存的正文', revision: 3 }
        },
        async projectId => {
          events.push('create')
          expect(projectId).toBe('project-1')
          return nextChapter
        },
        action => {
          if (action.type === 'chapterCreated') events.push('chapterCreated')
          dispatched.push(action)
        },
      )

      // Save of the old chapter strictly precedes the creation and switch.
      expect(events).toEqual(['save', 'create', 'chapterCreated'])
      expect(result).toBe(nextChapter)
      expect(dispatched.some(action => action.type === 'chapterCreated')).toBe(true)
    })

    it('aborts creation and switching when the flush save fails, keeping the draft', async () => {
      let createCalled = false
      const dispatched: WorkspaceAction[] = []
      const result = await createNextChapterFlow(
        'project-1',
        true,
        async () => null,
        async () => {
          createCalled = true
          return nextChapter
        },
        action => dispatched.push(action),
      )

      expect(result).toBeNull()
      expect(createCalled).toBe(false)
      expect(dispatched.some(action => action.type === 'chapterCreated')).toBe(false)

      // Without a chapterCreated dispatch the reducer never replaces the
      // current chapter or its unsaved draft.
      const opened = workspaceReducer(initialWorkspaceState, {
        type: 'projectSelected',
        project,
      })
      const edited = workspaceReducer(opened, {
        type: 'draftChanged',
        text: '还未保存的草稿',
      })
      const after = dispatched.reduce(workspaceReducer, edited)
      expect(after.activeChapterId).toBe('chapter-1')
      expect(after.draftText).toBe('还未保存的草稿')
      expect(after.dirty).toBe(true)
    })

    it('skips the flush when the draft is clean', async () => {
      let saveCalled = false
      const result = await createNextChapterFlow(
        'project-1',
        false,
        async () => {
          saveCalled = true
          return null
        },
        async () => nextChapter,
        () => {},
      )

      expect(saveCalled).toBe(false)
      expect(result).toBe(nextChapter)
    })
  })

  describe('book-level blueprint', () => {
    function openProject(): WorkspaceState {
      return workspaceReducer(initialWorkspaceState, {
        type: 'projectSelected',
        project,
      })
    }

    it('only sets the pending blueprint, leaving the draft and chapter candidate alone', () => {
      const generated = workspaceReducer(openProject(), {
        type: 'blueprintGenerated',
        candidate: blueprintCandidate,
      })

      expect(generated.pendingBlueprint?.id).toBe('blueprint-candidate-1')
      expect(generated.draftText).toBe('作者正文')
      expect(generated.dirty).toBe(false)
      expect(generated.activeProject?.chapters[0].canon_text).toBe('作者正文')
      expect(generated.pendingCandidate).toBeNull()
      expect(generated.appliedBlueprint).toBeNull()
      expect(generated.blueprintBusy).toBe(false)
    })

    it('drops a blueprint candidate generated for a different project', () => {
      const generated = workspaceReducer(openProject(), {
        type: 'blueprintGenerated',
        candidate: { ...blueprintCandidate, project_id: 'other-project' },
      })

      expect(generated.pendingBlueprint).toBeNull()
      expect(generated.blueprintBusy).toBe(false)
    })

    it('applies the blueprint and clears the pending candidate', () => {
      const generated = workspaceReducer(openProject(), {
        type: 'blueprintGenerated',
        candidate: blueprintCandidate,
      })
      const result: BlueprintAcceptResult = {
        blueprint,
        candidate: { ...blueprintCandidate, status: 'accepted', accepted_at: '2026-08-10T00:02:00Z' },
      }

      const applied = workspaceReducer(generated, { type: 'blueprintApplied', projectId: 'project-1', result })

      expect(applied.appliedBlueprint?.id).toBe('blueprint-1')
      expect(applied.appliedBlueprint?.revision).toBe(1)
      expect(applied.pendingBlueprint).toBeNull()
      expect(applied.blueprintBusy).toBe(false)
      expect(applied.draftText).toBe('作者正文')
    })

    it('ignores a late accept response from another project', () => {
      // 项目 A（project-1）的 accept 已发出；响应到达前用户已切到项目 B。
      // A 的 applied 响应不得改变 B 的 appliedBlueprint，也不得清掉 B 的
      // 待预览候选。
      const projectB: Project = { ...project, id: 'project-2' }
      const onProjectB = workspaceReducer(initialWorkspaceState, {
        type: 'projectSelected',
        project: projectB,
      })
      const withPendingB = workspaceReducer(onProjectB, {
        type: 'blueprintGenerated',
        candidate: { ...blueprintCandidate, id: 'blueprint-candidate-B', project_id: 'project-2' },
      })
      const aResult: BlueprintAcceptResult = {
        blueprint: { ...blueprint, id: 'blueprint-A', project_id: 'project-1' },
        candidate: { ...blueprintCandidate, status: 'accepted', accepted_at: '2026-08-10T00:02:00Z' },
      }

      const afterLate = workspaceReducer(withPendingB, {
        type: 'blueprintApplied',
        projectId: 'project-1',
        result: aResult,
      })

      expect(afterLate.appliedBlueprint).toBeNull()
      expect(afterLate.pendingBlueprint?.id).toBe('blueprint-candidate-B')
      expect(afterLate.blueprintBusy).toBe(false)
    })

    it('applies a blueprint when the accept response matches the active project', () => {
      const result: BlueprintAcceptResult = {
        blueprint,
        candidate: { ...blueprintCandidate, status: 'accepted', accepted_at: '2026-08-10T00:02:00Z' },
      }

      const applied = workspaceReducer(openProject(), {
        type: 'blueprintApplied',
        projectId: 'project-1',
        result,
      })

      expect(applied.appliedBlueprint?.id).toBe('blueprint-1')
      expect(applied.pendingBlueprint).toBeNull()
      expect(applied.blueprintBusy).toBe(false)
    })

    it('ignores a late blueprintLoaded response from another project', () => {
      const projectB: Project = { ...project, id: 'project-2' }
      const onProjectB = workspaceReducer(initialWorkspaceState, {
        type: 'projectSelected',
        project: projectB,
      })

      const afterLate = workspaceReducer(onProjectB, {
        type: 'blueprintLoaded',
        projectId: 'project-1',
        blueprint,
      })

      expect(afterLate.appliedBlueprint).toBeNull()
      expect(afterLate.blueprintBusy).toBe(false)
    })

    it('discard clears only the pending blueprint', () => {
      const generated = workspaceReducer(openProject(), {
        type: 'blueprintGenerated',
        candidate: blueprintCandidate,
      })

      const discarded = workspaceReducer(generated, { type: 'blueprintDiscarded' })

      expect(discarded.pendingBlueprint).toBeNull()
      expect(discarded.blueprintBusy).toBe(false)
      expect(discarded.appliedBlueprint).toBeNull()
      expect(discarded.draftText).toBe('作者正文')
    })

    it('blueprintLoaded(null) clears the applied blueprint', () => {
      const applied = workspaceReducer(openProject(), {
        type: 'blueprintApplied',
        projectId: 'project-1',
        result: { blueprint, candidate: blueprintCandidate },
      })
      expect(applied.appliedBlueprint).not.toBeNull()

      const reloaded = workspaceReducer(applied, { type: 'blueprintLoaded', projectId: 'project-1', blueprint: null })

      expect(reloaded.appliedBlueprint).toBeNull()
      expect(reloaded.blueprintBusy).toBe(false)
    })

    it('switching projects resets every blueprint field', () => {
      const withCandidate = workspaceReducer(openProject(), {
        type: 'blueprintGenerated',
        candidate: blueprintCandidate,
      })
      // blueprintLoaded keeps the pending candidate while setting the applied
      // blueprint, so all three fields can be asserted in one pass.
      const withBlueprint = workspaceReducer(withCandidate, {
        type: 'blueprintLoaded',
        projectId: 'project-1',
        blueprint,
      })
      const busy = workspaceReducer(withBlueprint, { type: 'blueprintApplyStarted' })
      expect(busy.pendingBlueprint).not.toBeNull()
      expect(busy.appliedBlueprint).not.toBeNull()
      expect(busy.blueprintBusy).toBe(true)

      const reselected = workspaceReducer(busy, { type: 'projectSelected', project })

      expect(reselected.pendingBlueprint).toBeNull()
      expect(reselected.appliedBlueprint).toBeNull()
      expect(reselected.blueprintBusy).toBe(false)
    })

    it('a failed action resets the blueprint busy flag', () => {
      const started = workspaceReducer(initialWorkspaceState, { type: 'blueprintApplyStarted' })
      expect(started.blueprintBusy).toBe(true)

      const failed = workspaceReducer(started, { type: 'failed', message: '本地服务请求失败' })

      expect(failed.blueprintBusy).toBe(false)
    })

    it('keeps chapter candidates and blueprint candidates independent', () => {
      const selected = openProject()
      const withChapter = workspaceReducer(selected, {
        type: 'candidateGenerated',
        candidate,
      })
      expect(withChapter.pendingCandidate?.id).toBe('candidate-1')

      const withBlueprint = workspaceReducer(withChapter, {
        type: 'blueprintGenerated',
        candidate: blueprintCandidate,
      })

      expect(withBlueprint.pendingCandidate?.id).toBe('candidate-1')
      expect(withBlueprint.pendingBlueprint?.id).toBe('blueprint-candidate-1')
      expect(withBlueprint.activeProject?.chapters[0].canon_text).toBe('作者正文')
    })
  })

  describe('narrative state continuity', () => {
    const narrativeState: NarrativeState = {
      characters: [{ name: '沈砚', knowledge: '负责接收记忆的调查员。' }],
      world_facts: ['记忆无法伪造'],
      plot_threads: ['调查船的失踪'],
      foreshadows: ['预感风暴将至'],
    }

    const stateCandidate: StateCandidate = {
      id: 'state-candidate-1',
      project_id: 'project-1',
      chapter_id: 'chapter-1',
      chapter_revision: 3,
      source_commit_id: 'commit-1',
      state: narrativeState,
      status: 'pending',
      created_at: '2026-08-10T00:01:00Z',
      accepted_at: null,
      canon_fingerprint: [['chapter-1', 3]],
    }

    const appliedState: AppliedState = {
      id: 'applied-state-1',
      project_id: 'project-1',
      version: 1,
      state: narrativeState,
      source_candidate_id: 'state-candidate-1',
      source_chapter_id: 'chapter-1',
      source_chapter_revision: 3,
      source_commit_id: 'commit-1',
      created_at: '2026-08-10T00:02:00Z',
      updated_at: '2026-08-10T00:02:00Z',
      stale: false,
      canon_fingerprint: [['chapter-1', 3]],
    }

    function openProject(): WorkspaceState {
      return workspaceReducer(initialWorkspaceState, {
        type: 'projectSelected',
        project,
      })
    }

    it('loads the applied state and candidates of the active project', () => {
      const loaded = workspaceReducer(openProject(), {
        type: 'stateCandidatesLoaded',
        projectId: 'project-1',
        candidates: [stateCandidate],
      })
      expect(loaded.stateCandidates).toEqual([stateCandidate])

      const withApplied = workspaceReducer(loaded, {
        type: 'appliedStateLoaded',
        projectId: 'project-1',
        appliedState,
      })
      expect(withApplied.appliedState).toEqual(appliedState)
    })

    it('ignores late state loads for a project the user has left', () => {
      const projectB: Project = { ...project, id: 'project-2' }
      const onProjectB = workspaceReducer(initialWorkspaceState, {
        type: 'projectSelected',
        project: projectB,
      })

      const afterCandidates = workspaceReducer(onProjectB, {
        type: 'stateCandidatesLoaded',
        projectId: 'project-1',
        candidates: [stateCandidate],
      })
      expect(afterCandidates.stateCandidates).toEqual([])

      const afterApplied = workspaceReducer(afterCandidates, {
        type: 'appliedStateLoaded',
        projectId: 'project-1',
        appliedState,
      })
      expect(afterApplied.appliedState).toBeNull()
    })

    it('applies a state candidate, replaces the candidate and resets the busy flag', () => {
      const withCandidate = workspaceReducer(openProject(), {
        type: 'stateCandidatesLoaded',
        projectId: 'project-1',
        candidates: [stateCandidate],
      })
      const busy = workspaceReducer(withCandidate, { type: 'stateApplyStarted' })
      expect(busy.stateBusy).toBe(true)

      const acceptedCandidate: StateCandidate = {
        ...stateCandidate,
        status: 'accepted',
        accepted_at: '2026-08-10T00:05:00Z',
      }
      const applied = workspaceReducer(busy, {
        type: 'stateApplied',
        projectId: 'project-1',
        result: {
          applied_state: { ...appliedState, version: 2 },
          candidate: acceptedCandidate,
        },
      })

      expect(applied.appliedState?.version).toBe(2)
      expect(applied.appliedState?.stale).toBe(false)
      expect(applied.stateCandidates.map(candidate => candidate.status)).toEqual(['accepted'])
      expect(applied.stateBusy).toBe(false)
    })

    it('only resets the busy flag when a state apply answers for another project', () => {
      const busy = workspaceReducer(openProject(), { type: 'stateApplyStarted' })
      expect(busy.stateBusy).toBe(true)

      const late = workspaceReducer(busy, {
        type: 'stateApplied',
        projectId: 'project-2',
        result: { applied_state: appliedState, candidate: stateCandidate },
      })

      expect(late.stateBusy).toBe(false)
      expect(late.appliedState).toBeNull()
      expect(late.stateCandidates).toEqual([])
    })

    it('marks a rejected state candidate without touching the applied state', () => {
      const withCandidate = workspaceReducer(openProject(), {
        type: 'stateCandidatesLoaded',
        projectId: 'project-1',
        candidates: [stateCandidate],
      })

      const rejected = workspaceReducer(withCandidate, {
        type: 'stateRejected',
        projectId: 'project-1',
        candidateId: 'state-candidate-1',
      })

      expect(rejected.stateCandidates.map(candidate => candidate.status)).toEqual(['rejected'])
      expect(rejected.appliedState).toBeNull()
    })

    it('prepends a regenerated candidate and replaces an existing same-id one', () => {
      const first = workspaceReducer(openProject(), {
        type: 'stateCandidateCreated',
        projectId: 'project-1',
        candidate: stateCandidate,
      })
      expect(first.stateCandidates.map(candidate => candidate.id)).toEqual(['state-candidate-1'])

      const second: StateCandidate = {
        ...stateCandidate,
        id: 'state-candidate-2',
        created_at: '2026-08-10T00:06:00Z',
      }
      const withTwo = workspaceReducer(first, {
        type: 'stateCandidateCreated',
        projectId: 'project-1',
        candidate: second,
      })
      expect(withTwo.stateCandidates.map(candidate => candidate.id)).toEqual([
        'state-candidate-2',
        'state-candidate-1',
      ])

      const regenerated: StateCandidate = {
        ...stateCandidate,
        created_at: '2026-08-10T00:07:00Z',
      }
      const deduped = workspaceReducer(withTwo, {
        type: 'stateCandidateCreated',
        projectId: 'project-1',
        candidate: regenerated,
      })
      expect(deduped.stateCandidates.map(candidate => candidate.id)).toEqual([
        'state-candidate-1',
        'state-candidate-2',
      ])
    })

    it('drops a state candidate created for a different project', () => {
      const after = workspaceReducer(openProject(), {
        type: 'stateCandidateCreated',
        projectId: 'project-2',
        candidate: stateCandidate,
      })
      expect(after.stateCandidates).toEqual([])
    })

    it('joins an auto-generated state candidate after accepting a chapter candidate', () => {
      const result: AcceptResult = {
        chapter: { ...project.chapters[0], canon_text: candidate.content, revision: 3 },
        candidate: { ...candidate, status: 'accepted', accepted_at: '2026-08-10T00:02:00Z' },
        commit: {
          id: 'commit-1', chapter_id: 'chapter-1', candidate_id: 'candidate-1',
          chapter_revision: 3, rollback_text: '作者正文', committed_text: candidate.content,
          created_at: '2026-08-10T00:02:00Z',
        },
        state_snapshot: {
          id: 'state-1', project_id: 'project-1', chapter_id: 'chapter-1',
          chapter_revision: 3, created_at: '2026-08-10T00:02:00Z',
          state: { chapter_revision: 3, word_count: 18, active_characters: ['沈砚'], introduced_facts: ['广播再次响起'] },
        },
        state_candidate: stateCandidate,
      }

      const accepted = workspaceReducer(openProject(), {
        type: 'candidateAccepted',
        result,
      })

      expect(accepted.stateCandidates.map(candidate => candidate.id)).toEqual(['state-candidate-1'])
      expect(accepted.appliedState).toBeNull()
    })

    it('joins the state candidate even for an accept of a non-active chapter', () => {
      const chapterTwo: Chapter = {
        id: 'chapter-2',
        project_id: 'project-1',
        number: 2,
        title: '第二章',
        canon_text: '',
        revision: 0,
        created_at: '2026-08-10T00:10:00Z',
        updated_at: '2026-08-10T00:10:00Z',
      }
      const twoChapterProject: Project = {
        ...project,
        chapters: [project.chapters[0], chapterTwo],
      }
      // chapter-1 stays active while the accept lands for chapter-2 of the
      // same project; the state candidate is project-level so it still joins.
      const opened = workspaceReducer(initialWorkspaceState, {
        type: 'projectSelected',
        project: twoChapterProject,
      })
      const result: AcceptResult = {
        chapter: { ...chapterTwo, canon_text: '第二章正文', revision: 1 },
        candidate: { ...candidate, chapter_id: 'chapter-2', content: '第二章正文' },
        commit: {
          id: 'commit-2', chapter_id: 'chapter-2', candidate_id: 'candidate-1',
          chapter_revision: 1, rollback_text: '', committed_text: '第二章正文',
          created_at: '2026-08-10T00:11:00Z',
        },
        state_snapshot: {
          id: 'state-2', project_id: 'project-1', chapter_id: 'chapter-2',
          chapter_revision: 1, created_at: '2026-08-10T00:11:00Z',
          state: { chapter_revision: 1, word_count: 6, active_characters: [], introduced_facts: [] },
        },
        state_candidate: { ...stateCandidate, chapter_id: 'chapter-2' },
      }

      const accepted = workspaceReducer(opened, { type: 'candidateAccepted', result })

      expect(accepted.activeChapterId).toBe('chapter-1')
      expect(accepted.stateCandidates.map(candidate => candidate.id)).toEqual(['state-candidate-1'])
    })

    it('leaves the list untouched when no state candidate is attached', () => {
      const result: AcceptResult = {
        chapter: { ...project.chapters[0], canon_text: candidate.content, revision: 3 },
        candidate: { ...candidate, status: 'accepted', accepted_at: '2026-08-10T00:02:00Z' },
        commit: {
          id: 'commit-1', chapter_id: 'chapter-1', candidate_id: 'candidate-1',
          chapter_revision: 3, rollback_text: '作者正文', committed_text: candidate.content,
          created_at: '2026-08-10T00:02:00Z',
        },
        state_snapshot: {
          id: 'state-1', project_id: 'project-1', chapter_id: 'chapter-1',
          chapter_revision: 3, created_at: '2026-08-10T00:02:00Z',
          state: { chapter_revision: 3, word_count: 18, active_characters: ['沈砚'], introduced_facts: ['广播再次响起'] },
        },
        state_candidate: null,
      }

      const accepted = workspaceReducer(openProject(), { type: 'candidateAccepted', result })

      expect(accepted.stateCandidates).toEqual([])
    })

    it('a failed action resets the state busy flag', () => {
      const started = workspaceReducer(initialWorkspaceState, { type: 'stateApplyStarted' })
      expect(started.stateBusy).toBe(true)

      const failed = workspaceReducer(started, { type: 'failed', message: '本地服务请求失败' })

      expect(failed.stateBusy).toBe(false)
    })

    it('switching projects resets the state fields', () => {
      const withState = workspaceReducer(openProject(), {
        type: 'appliedStateLoaded',
        projectId: 'project-1',
        appliedState,
      })
      const withCandidate = workspaceReducer(withState, {
        type: 'stateCandidateCreated',
        projectId: 'project-1',
        candidate: stateCandidate,
      })
      const busy = workspaceReducer(withCandidate, { type: 'stateApplyStarted' })
      expect(busy.appliedState).not.toBeNull()
      expect(busy.stateCandidates).not.toEqual([])
      expect(busy.stateBusy).toBe(true)

      const reselected = workspaceReducer(busy, {
        type: 'projectSelected',
        project: { ...project, id: 'project-2' },
      })

      expect(reselected.appliedState).toBeNull()
      expect(reselected.stateCandidates).toEqual([])
      expect(reselected.stateBusy).toBe(false)
    })

    it('detects whether the applied state is stale via its canon fingerprint', () => {
      expect(isAppliedStateStale(null, project)).toBe(false)

      const revision = project.chapters[0].revision
      const matching: AppliedState = {
        ...appliedState,
        canon_fingerprint: [['chapter-1', revision]],
      }
      expect(isAppliedStateStale(matching, project)).toBe(false)

      // An earlier chapter edit moves the fingerprint: state is stale even
      // though the source chapter itself is untouched (transitive staleness).
      const mismatched: AppliedState = {
        ...appliedState,
        canon_fingerprint: [['chapter-1', revision + 1]],
      }
      expect(isAppliedStateStale(mismatched, project)).toBe(true)

      const missingChapter: AppliedState = {
        ...appliedState,
        canon_fingerprint: [['chapter-missing', 1]],
      }
      expect(isAppliedStateStale(missingChapter, project)).toBe(true)

      // A legacy applied state without a fingerprint is never silently fresh.
      const legacy: AppliedState = { ...appliedState, canon_fingerprint: null }
      expect(isAppliedStateStale(legacy, project)).toBe(true)
    })

    it('diffs character knowledge by name and set-differences the lists', () => {
      const before: NarrativeState = {
        characters: [
          { name: '沈砚', knowledge: '旧知识' },
          { name: '林见鹿', knowledge: '保持不变' },
        ],
        world_facts: ['记忆无法伪造', '大陆分裂'],
        plot_threads: ['调查船的失踪'],
        foreshadows: ['预感风暴将至'],
      }
      const after: NarrativeState = {
        characters: [
          { name: '林见鹿', knowledge: '保持不变' },
          { name: '周循', knowledge: '新角色知识' },
        ],
        world_facts: ['记忆无法伪造', '港口的禁航令'],
        plot_threads: ['调查船的失踪', '寻找信号源'],
        foreshadows: ['预感风暴将至'],
      }

      const diff = diffNarrativeState(before, after)

      expect(diff.characters).toEqual([
        { name: '林见鹿', before: '保持不变', after: '保持不变' },
        { name: '周循', before: null, after: '新角色知识' },
        { name: '沈砚', before: '旧知识', after: null },
      ])
      expect(diff.addedWorldFacts).toEqual(['港口的禁航令'])
      expect(diff.removedWorldFacts).toEqual(['大陆分裂'])
      expect(diff.addedPlotThreads).toEqual(['寻找信号源'])
      expect(diff.removedPlotThreads).toEqual([])
      expect(diff.addedForeshadows).toEqual([])
      expect(diff.removedForeshadows).toEqual([])
    })

    it('diffs against a missing previous state as all-new and deduplicates', () => {
      const diff = diffNarrativeState(null, {
        ...narrativeState,
        world_facts: ['记忆无法伪造', '记忆无法伪造'],
      })

      expect(diff.characters).toEqual([
        { name: '沈砚', before: null, after: '负责接收记忆的调查员。' },
      ])
      expect(diff.addedWorldFacts).toEqual(['记忆无法伪造'])
      expect(diff.addedPlotThreads).toEqual(['调查船的失踪'])
      expect(diff.addedForeshadows).toEqual(['预感风暴将至'])
      expect(diff.removedWorldFacts).toEqual([])
      expect(diff.removedPlotThreads).toEqual([])
      expect(diff.removedForeshadows).toEqual([])
    })
  })
  describe('multi-candidate batch review', () => {
    function batchCandidate(id: string, index: number): GeneratorCandidate {
      return {
        id,
        chapter_id: 'chapter-1',
        instruction: '推进未知威胁，并保持当前视角与克制悬疑语气',
        content: `作者正文\n\n第 ${index + 1} 个候选的续写。`,
        source_revision: 2,
        status: 'pending',
        created_at: '2026-08-10T00:03:00Z',
        accepted_at: null,
        index_in_batch: index,
        metrics: null,
      }
    }

    function batch(ids: string[] = ['candidate-b0', 'candidate-b1']): CandidateBatch {
      return {
        chapter_id: 'chapter-1',
        batch_id: 'run-1',
        source_revision: 2,
        requested_count: 2,
        calls_made: 2,
        provider_name: 'deterministic-local',
        batch_fingerprint: 'a1b2c3d4e5f60718',
        warnings: ['模型为确定性本地模式，质量评价为启发式。'],
        candidates: ids.map((id, index) => batchCandidate(id, index)),
      }
    }

    function generateBatch(state: WorkspaceState, epoch = 1, ids?: string[]): WorkspaceState {
      const started = workspaceReducer(state, {
        type: 'candidateBatchStarted',
        chapterId: 'chapter-1',
        epoch,
      })
      return workspaceReducer(started, {
        type: 'candidateBatchGenerated',
        chapterId: 'chapter-1',
        batch: ids ? batch(ids) : batch(),
        epoch,
      })
    }

    it('starts a batch generation, clearing any previous batch and selection', () => {
      const generated = generateBatch(workspaceReducer(initialWorkspaceState, {
        type: 'projectSelected',
        project,
      }))
      expect(generated.candidateBatch).not.toBeNull()
      const selected = workspaceReducer(generated, {
        type: 'candidateBatchSelectionChanged',
        candidateId: 'candidate-b0',
      })
      expect(selected.selectedCandidateId).toBe('candidate-b0')

      const started = workspaceReducer(selected, {
        type: 'candidateBatchStarted',
        chapterId: 'chapter-1',
        epoch: 2,
      })

      expect(started.generating).toBe(true)
      expect(started.candidateBatch).toBeNull()
      expect(started.selectedCandidateId).toBeNull()
    })

    it('applies a generated batch for the active chapter and resets generating', () => {
      const opened = workspaceReducer(initialWorkspaceState, {
        type: 'projectSelected',
        project,
      })
      const started = workspaceReducer(opened, {
        type: 'candidateBatchStarted',
        chapterId: 'chapter-1',
        epoch: 1,
      })
      expect(started.generating).toBe(true)

      const generated = workspaceReducer(started, {
        type: 'candidateBatchGenerated',
        chapterId: 'chapter-1',
        batch: batch(),
        epoch: 1,
      })

      expect(generated.generating).toBe(false)
      expect(generated.candidateBatch?.candidates).toHaveLength(2)
      expect(generated.candidateBatch?.provider_name).toBe('deterministic-local')
      expect(generated.candidateBatch?.source_revision).toBe(2)
      expect(generated.selectedCandidateId).toBeNull()
      expect(generated.draftText).toBe('作者正文')
      expect(generated.activeProject?.chapters[0].canon_text).toBe('作者正文')
    })

    it('does not paint a late batch of the old chapter onto the new chapter', () => {
      const chapterTwo: Project['chapters'][number] = {
        id: 'chapter-2',
        project_id: 'project-1',
        number: 2,
        title: '第二章',
        canon_text: '第二章正文',
        revision: 1,
        created_at: '2026-08-10T00:10:00Z',
        updated_at: '2026-08-10T00:10:00Z',
      }
      const opened = workspaceReducer(initialWorkspaceState, {
        type: 'projectSelected',
        project: { ...project, chapters: [project.chapters[0], chapterTwo] },
      })
      const started = workspaceReducer(opened, {
        type: 'candidateBatchStarted',
        chapterId: 'chapter-1',
        epoch: 1,
      })
      const switched = workspaceReducer(started, {
        type: 'chapterSelected',
        chapterId: 'chapter-2',
      })

      const result = workspaceReducer(switched, {
        type: 'candidateBatchGenerated',
        chapterId: 'chapter-1',
        batch: batch(),
        epoch: 1,
      })

      expect(result.activeChapterId).toBe('chapter-2')
      expect(result.candidateBatch).toBeNull()
      expect(result.draftText).toBe('第二章正文')
      // The stale completion still releases the generating flag so the new
      // chapter is never stuck busy.
      expect(result.generating).toBe(false)
    })

    it('keeps only the newest batch when an older response arrives late', () => {
      const opened = workspaceReducer(initialWorkspaceState, {
        type: 'projectSelected',
        project,
      })
      const first = workspaceReducer(opened, {
        type: 'candidateBatchStarted',
        chapterId: 'chapter-1',
        epoch: 1,
      })
      const second = workspaceReducer(first, {
        type: 'candidateBatchStarted',
        chapterId: 'chapter-1',
        epoch: 2,
      })

      // The older generation's response arrives after a newer batch started;
      // it must not replace the in-flight newer batch.
      const stale = workspaceReducer(second, {
        type: 'candidateBatchGenerated',
        chapterId: 'chapter-1',
        batch: batch(['stale-0', 'stale-1']),
        epoch: 1,
      })

      expect(stale.candidateBatch).toBeNull()
      expect(stale.generating).toBe(true)

      const latest = workspaceReducer(stale, {
        type: 'candidateBatchGenerated',
        chapterId: 'chapter-1',
        batch: batch(['fresh-0', 'fresh-1']),
        epoch: 2,
      })

      expect(latest.candidateBatch?.candidates.map(candidate => candidate.id)).toEqual(['fresh-0', 'fresh-1'])
      expect(latest.generating).toBe(false)
    })

    it('changes the selection only for a candidate id present in the batch', () => {
      const opened = workspaceReducer(initialWorkspaceState, {
        type: 'projectSelected',
        project,
      })
      const generated = generateBatch(opened)

      const valid = workspaceReducer(generated, {
        type: 'candidateBatchSelectionChanged',
        candidateId: 'candidate-b1',
      })
      expect(valid.selectedCandidateId).toBe('candidate-b1')

      const invalid = workspaceReducer(valid, {
        type: 'candidateBatchSelectionChanged',
        candidateId: 'candidate-nope',
      })
      expect(invalid.selectedCandidateId).toBe('candidate-b1')

      const noBatch = workspaceReducer(opened, {
        type: 'candidateBatchSelectionChanged',
        candidateId: 'candidate-b0',
      })
      expect(noBatch.selectedCandidateId).toBeNull()
    })

    it('discards one candidate, dropping a removed selection and keeping the rest', () => {
      const opened = workspaceReducer(initialWorkspaceState, {
        type: 'projectSelected',
        project,
      })
      const generated = generateBatch(opened)
      const selected = workspaceReducer(generated, {
        type: 'candidateBatchSelectionChanged',
        candidateId: 'candidate-b1',
      })

      const discarded = workspaceReducer(selected, {
        type: 'candidateDiscarded',
        candidateId: 'candidate-b1',
        chapterId: 'chapter-1',
      })

      expect(discarded.candidateBatch?.candidates.map(candidate => candidate.id)).toEqual(['candidate-b0'])
      expect(discarded.selectedCandidateId).toBeNull()
    })

    it('discarding the last candidate clears the batch and the selection', () => {
      const opened = workspaceReducer(initialWorkspaceState, {
        type: 'projectSelected',
        project,
      })
      const generated = generateBatch(opened, 1, ['candidate-only'])
      const selected = workspaceReducer(generated, {
        type: 'candidateBatchSelectionChanged',
        candidateId: 'candidate-only',
      })

      const discarded = workspaceReducer(selected, {
        type: 'candidateDiscarded',
        candidateId: 'candidate-only',
        chapterId: 'chapter-1',
      })

      expect(discarded.candidateBatch).toBeNull()
      expect(discarded.selectedCandidateId).toBeNull()
    })

    it('ignores a discard recorded for a chapter the user has left', () => {
      const chapterTwo: Project['chapters'][number] = {
        id: 'chapter-2',
        project_id: 'project-1',
        number: 2,
        title: '第二章',
        canon_text: '第二章正文',
        revision: 1,
        created_at: '2026-08-10T00:10:00Z',
        updated_at: '2026-08-10T00:10:00Z',
      }
      const opened = workspaceReducer(initialWorkspaceState, {
        type: 'projectSelected',
        project: { ...project, chapters: [project.chapters[0], chapterTwo] },
      })
      const generated = generateBatch(opened)
      const switched = workspaceReducer(generated, {
        type: 'chapterSelected',
        chapterId: 'chapter-2',
      })

      const result = workspaceReducer(switched, {
        type: 'candidateDiscarded',
        candidateId: 'candidate-b0',
        chapterId: 'chapter-1',
      })

      expect(result.activeChapterId).toBe('chapter-2')
      expect(result.candidateBatch).toBeNull()
      expect(result.draftText).toBe('第二章正文')
    })

    it('switching chapters clears the batch and the selection', () => {
      const chapterTwo: Project['chapters'][number] = {
        id: 'chapter-2',
        project_id: 'project-1',
        number: 2,
        title: '第二章',
        canon_text: '第二章正文',
        revision: 1,
        created_at: '2026-08-10T00:10:00Z',
        updated_at: '2026-08-10T00:10:00Z',
      }
      const opened = workspaceReducer(initialWorkspaceState, {
        type: 'projectSelected',
        project: { ...project, chapters: [project.chapters[0], chapterTwo] },
      })
      const generated = generateBatch(opened)
      const selected = workspaceReducer(generated, {
        type: 'candidateBatchSelectionChanged',
        candidateId: 'candidate-b0',
      })

      const switched = workspaceReducer(selected, {
        type: 'chapterSelected',
        chapterId: 'chapter-2',
      })

      expect(switched.candidateBatch).toBeNull()
      expect(switched.selectedCandidateId).toBeNull()
    })

    it('switching projects clears the batch and the selection', () => {
      const opened = workspaceReducer(initialWorkspaceState, {
        type: 'projectSelected',
        project,
      })
      const generated = generateBatch(opened)
      const selected = workspaceReducer(generated, {
        type: 'candidateBatchSelectionChanged',
        candidateId: 'candidate-b0',
      })
      const otherProject: Project = {
        ...project,
        id: 'project-2',
        chapters: [{ ...project.chapters[0], id: 'chapter-B' }],
      }

      const reselected = workspaceReducer(selected, {
        type: 'projectSelected',
        project: otherProject,
      })

      expect(reselected.candidateBatch).toBeNull()
      expect(reselected.selectedCandidateId).toBeNull()
    })

    it('clears the batch explicitly and ignores a cleared action for another chapter', () => {
      const opened = workspaceReducer(initialWorkspaceState, {
        type: 'projectSelected',
        project,
      })
      const generated = generateBatch(opened)
      const selected = workspaceReducer(generated, {
        type: 'candidateBatchSelectionChanged',
        candidateId: 'candidate-b0',
      })

      const ignored = workspaceReducer(selected, {
        type: 'candidateBatchCleared',
        chapterId: 'other-chapter',
      })
      expect(ignored.candidateBatch).not.toBeNull()
      expect(ignored.selectedCandidateId).toBe('candidate-b0')

      const cleared = workspaceReducer(selected, {
        type: 'candidateBatchCleared',
        chapterId: 'chapter-1',
      })
      expect(cleared.candidateBatch).toBeNull()
      expect(cleared.selectedCandidateId).toBeNull()
    })

    it('accepting a batch candidate clears the batch and the selection', () => {
      const opened = workspaceReducer(initialWorkspaceState, {
        type: 'projectSelected',
        project,
      })
      const generated = generateBatch(opened)
      const selected = workspaceReducer(generated, {
        type: 'candidateBatchSelectionChanged',
        candidateId: 'candidate-b1',
      })
      const acceptedCandidate = generated.candidateBatch!.candidates[1]
      const result: AcceptResult = {
        chapter: { ...project.chapters[0], canon_text: acceptedCandidate.content, revision: 3 },
        candidate: { ...acceptedCandidate, status: 'accepted', accepted_at: '2026-08-10T00:04:00Z' },
        commit: {
          id: 'commit-b1', chapter_id: 'chapter-1', candidate_id: acceptedCandidate.id,
          chapter_revision: 3, rollback_text: '作者正文', committed_text: acceptedCandidate.content,
          created_at: '2026-08-10T00:04:00Z',
        },
        state_snapshot: {
          id: 'state-1', project_id: 'project-1', chapter_id: 'chapter-1',
          chapter_revision: 3, created_at: '2026-08-10T00:04:00Z',
          state: { chapter_revision: 3, word_count: 12, active_characters: [], introduced_facts: [] },
        },
        state_candidate: null,
      }

      const accepted = workspaceReducer(selected, { type: 'candidateAccepted', result })

      expect(accepted.candidateBatch).toBeNull()
      expect(accepted.selectedCandidateId).toBeNull()
      expect(accepted.draftText).toBe(acceptedCandidate.content)
      expect(accepted.pendingCandidate).toBeNull()
    })

    it('keeps the batch when the accepted candidate does not belong to it', () => {
      const opened = workspaceReducer(initialWorkspaceState, {
        type: 'projectSelected',
        project,
      })
      const generated = generateBatch(opened)
      const selected = workspaceReducer(generated, {
        type: 'candidateBatchSelectionChanged',
        candidateId: 'candidate-b0',
      })
      const result: AcceptResult = {
        chapter: { ...project.chapters[0], canon_text: candidate.content, revision: 3 },
        candidate: { ...candidate, status: 'accepted', accepted_at: '2026-08-10T00:02:00Z' },
        commit: {
          id: 'commit-1', chapter_id: 'chapter-1', candidate_id: 'candidate-1',
          chapter_revision: 3, rollback_text: '作者正文', committed_text: candidate.content,
          created_at: '2026-08-10T00:02:00Z',
        },
        state_snapshot: {
          id: 'state-1', project_id: 'project-1', chapter_id: 'chapter-1',
          chapter_revision: 3, created_at: '2026-08-10T00:02:00Z',
          state: { chapter_revision: 3, word_count: 18, active_characters: ['沈砚'], introduced_facts: ['广播再次响起'] },
        },
        state_candidate: null,
      }

      const accepted = workspaceReducer(selected, { type: 'candidateAccepted', result })

      expect(accepted.candidateBatch?.candidates.map(item => item.id)).toEqual(['candidate-b0', 'candidate-b1'])
      expect(accepted.selectedCandidateId).toBe('candidate-b0')
    })
  })
  describe('switch chapter flow', () => {
    const chapterTwo: Chapter = {
      id: 'chapter-2',
      project_id: 'project-1',
      number: 2,
      title: '第二章',
      canon_text: '',
      revision: 0,
      created_at: '2026-08-10T00:10:00Z',
      updated_at: '2026-08-10T00:10:00Z',
    }

    it('switches immediately when the draft is clean', async () => {
      const events: string[] = []
      const result = await switchChapterFlow(
        'chapter-2',
        false,
        async () => { events.push('save'); return null },
        action => { events.push(`dispatch:${action.type}`) },
      )
      expect(events).toEqual(['dispatch:errorCleared', 'dispatch:chapterSelected'])
      expect(result).toBe(true)
    })

    it('flushes the dirty draft, then switches on success', async () => {
      const events: string[] = []
      const saved: Chapter = { ...project.chapters[0], canon_text: '保存的正文', revision: 3 }
      const result = await switchChapterFlow(
        'chapter-2',
        true,
        async () => { events.push('save'); return saved },
        action => { events.push(`dispatch:${action.type}`) },
      )
      expect(events).toEqual(['dispatch:errorCleared', 'save', 'dispatch:chapterSelected'])
      expect(result).toBe(true)
    })

    it('aborts the switch when the flush fails: no dispatch, draft survives', async () => {
      const events: string[] = []
      const result = await switchChapterFlow(
        'chapter-2',
        true,
        async () => { events.push('save'); return null },
        action => { events.push(`dispatch:${action.type}`) },
      )
      expect(events).toEqual(['dispatch:errorCleared', 'save'])
      expect(result).toBe(false)
    })

    it('never dispatches chapterSelected when the save throws', async () => {
      const events: string[] = []
      const result = await switchChapterFlow(
        'chapter-2',
        true,
        async () => { events.push('save'); throw new TypeError('boom') },
        action => { events.push(`dispatch:${action.type}`) },
      )
      expect(events).toEqual(['dispatch:errorCleared', 'save'])
      expect(result).toBe(false)
    })

    it('keeps a late save of the old chapter from painting onto the new one', () => {
      const twoChapterProject: Project = {
        ...project,
        chapters: [project.chapters[0], chapterTwo],
      }
      const opened = workspaceReducer(initialWorkspaceState, {
        type: 'projectSelected',
        project: twoChapterProject,
      })
      const switched = workspaceReducer(opened, {
        type: 'chapterSelected',
        chapterId: 'chapter-2',
      })
      expect(switched.activeChapterId).toBe('chapter-2')
      expect(switched.draftText).toBe('')

      // A save response for chapter-1 (the chapter we left) arrives late:
      // it updates the library copy only, never the current draft.
      const lateSave: Chapter = {
        ...project.chapters[0],
        canon_text: '第一章的迟到保存',
        revision: 3,
        updated_at: '2026-08-10T00:20:00Z',
      }
      const afterLate = workspaceReducer(switched, {
        type: 'chapterSaved',
        chapter: lateSave,
        savedText: '第一章的迟到保存',
      })

      expect(afterLate.activeChapterId).toBe('chapter-2')
      expect(afterLate.draftText).toBe('')
      // The active project view is untouched…
      expect(afterLate.activeProject?.chapters[0].canon_text).toBe('作者正文')
      // …while the library copy carries the late save of the old chapter.
      const libraryCopy = afterLate.projects.find(project => project.id === 'project-1')
      expect(libraryCopy?.chapters[0].canon_text).toBe('第一章的迟到保存')
    })
  })
})

describe('chapter switch', () => {
  it('flushes the dirty draft before switching, in save-then-select order', async () => {
    const events: string[] = []
    const dispatched: WorkspaceAction[] = []
    const result = await switchChapterFlow(
      'chapter-2',
      true,
      async () => {
        events.push('save')
        return { ...project.chapters[0], canon_text: '已保存', revision: 3 }
      },
      action => {
        if (action.type === 'chapterSelected') events.push('chapterSelected')
        dispatched.push(action)
      },
    )

    expect(events).toEqual(['save', 'chapterSelected'])
    expect(result).toBe(true)
    expect(dispatched.some(action => action.type === 'chapterSelected')).toBe(true)
  })

  it('aborts the switch when the flush save fails, keeping the current chapter and draft', async () => {
    const dispatched: WorkspaceAction[] = []
    const result = await switchChapterFlow(
      'chapter-2',
      true,
      async () => null,
      action => dispatched.push(action),
    )

    expect(result).toBe(false)
    expect(dispatched.some(action => action.type === 'chapterSelected')).toBe(false)

    // With no chapterSelected the reducer never replaces the current chapter
    // or its unsaved draft.
    const opened = workspaceReducer(initialWorkspaceState, {
      type: 'projectSelected',
      project,
    })
    const edited = workspaceReducer(opened, {
      type: 'draftChanged',
      text: '还未保存的草稿',
    })
    const after = dispatched.reduce(workspaceReducer, edited)
    expect(after.activeChapterId).toBe('chapter-1')
    expect(after.draftText).toBe('还未保存的草稿')
    expect(after.dirty).toBe(true)
  })

  it('aborts the switch when the flush save throws', async () => {
    const dispatched: WorkspaceAction[] = []
    const result = await switchChapterFlow(
      'chapter-2',
      true,
      async () => {
        throw new Error('boom')
      },
      action => dispatched.push(action),
    )

    expect(result).toBe(false)
    expect(dispatched.some(action => action.type === 'chapterSelected')).toBe(false)
  })

  it('switches without flushing when the draft is clean', async () => {
    let saveCalled = false
    const dispatched: WorkspaceAction[] = []
    const result = await switchChapterFlow(
      'chapter-2',
      false,
      async () => {
        saveCalled = true
        return null
      },
      action => dispatched.push(action),
    )

    expect(saveCalled).toBe(false)
    expect(result).toBe(true)
    expect(dispatched.some(action => action.type === 'chapterSelected')).toBe(true)
  })
})
