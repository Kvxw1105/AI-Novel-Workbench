import { describe, expect, it } from 'vitest'

import type { AcceptResult, Candidate, Project } from './api/types'
import { initialWorkspaceState, workspaceReducer } from './workspaceState'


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
})
