import { describe, expect, it, vi } from 'vitest'

import { ApiError, createApiClient } from './client'


const project = {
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
    title: '未命名章节',
    canon_text: '',
    revision: 0,
    created_at: '2026-08-10T00:00:00Z',
    updated_at: '2026-08-10T00:00:00Z',
  }],
}


const candidate = {
  id: 'candidate-1',
  chapter_id: 'chapter-1',
  instruction: '推进未知威胁',
  content: '雾里的广播再次响起。',
  source_revision: 0,
  status: 'pending' as const,
  created_at: '2026-08-10T00:00:00Z',
  accepted_at: null,
}


describe('local creation API client', () => {
  it('creates a project through the sidecar contract', async () => {
    const fetcher = vi.fn().mockResolvedValue(
      new Response(JSON.stringify(project), { status: 201 }),
    )
    const client = createApiClient('http://127.0.0.1:8765', fetcher)

    await expect(client.createProject({
      title: '烬海回声',
      premise: '失踪科考船发送私人记忆',
      genre: '近未来悬疑',
    })).resolves.toEqual(project)
    expect(fetcher).toHaveBeenCalledWith(
      'http://127.0.0.1:8765/api/projects',
      expect.objectContaining({
        method: 'POST',
        body: JSON.stringify({
          title: '烬海回声',
          premise: '失踪科考船发送私人记忆',
          genre: '近未来悬疑',
        }),
      }),
    )
  })

  it('creates the next chapter for a project', async () => {
    const created = {
      id: 'chapter-2',
      project_id: 'project-1',
      number: 2,
      title: '未命名章节',
      canon_text: '',
      revision: 0,
      created_at: '2026-08-10T00:10:00Z',
      updated_at: '2026-08-10T00:10:00Z',
    }
    const fetcher = vi.fn().mockResolvedValue(
      new Response(JSON.stringify(created), { status: 201 }),
    )
    const client = createApiClient('http://127.0.0.1:8765', fetcher)

    await expect(client.createChapter('project-1')).resolves.toEqual(created)
    expect(fetcher).toHaveBeenCalledWith(
      'http://127.0.0.1:8765/api/projects/project-1/chapters',
      expect.objectContaining({ method: 'POST' }),
    )
  })

  it('creates a candidate without accepting it', async () => {
    const fetcher = vi.fn().mockResolvedValue(
      new Response(JSON.stringify(candidate), { status: 201 }),
    )
    const client = createApiClient('http://127.0.0.1:8765', fetcher)

    await expect(
      client.generateCandidate('chapter-1', '推进未知威胁'),
    ).resolves.toEqual(candidate)
    expect(fetcher).toHaveBeenCalledWith(
      'http://127.0.0.1:8765/api/chapters/chapter-1/candidates',
      expect.objectContaining({
        method: 'POST',
        body: JSON.stringify({ instruction: '推进未知威胁' }),
      }),
    )
  })

  it('accepts a candidate through an explicit action', async () => {
    const accepted = {
      chapter: { ...project.chapters[0], canon_text: candidate.content, revision: 1 },
      candidate: { ...candidate, status: 'accepted', accepted_at: '2026-08-10T00:01:00Z' },
      commit: { id: 'commit-1', chapter_revision: 1 },
      state_snapshot: { id: 'state-1', chapter_revision: 1, state: { word_count: 11 } },
    }
    const fetcher = vi.fn().mockResolvedValue(
      new Response(JSON.stringify(accepted), { status: 200 }),
    )
    const client = createApiClient('http://127.0.0.1:8765', fetcher)

    await expect(client.acceptCandidate('candidate-1')).resolves.toEqual(accepted)
    expect(fetcher).toHaveBeenCalledWith(
      'http://127.0.0.1:8765/api/candidates/candidate-1/accept',
      expect.objectContaining({ method: 'POST' }),
    )
  })

  it('loads the latest narrative state when reopening a project', async () => {
    const snapshot = {
      id: 'state-1',
      project_id: 'project-1',
      chapter_id: 'chapter-1',
      chapter_revision: 2,
      state: { word_count: 111, active_characters: [], introduced_facts: ['广播再次响起'] },
      created_at: '2026-08-10T00:02:00Z',
    }
    const fetcher = vi.fn().mockResolvedValue(
      new Response(JSON.stringify(snapshot), { status: 200 }),
    )
    const client = createApiClient('http://127.0.0.1:8765', fetcher)

    await expect(client.getProjectState('project-1')).resolves.toEqual(snapshot)
    expect(fetcher).toHaveBeenCalledWith(
      'http://127.0.0.1:8765/api/projects/project-1/state',
      expect.any(Object),
    )
  })

  it('surfaces structured API failures', async () => {
    const fetcher = vi.fn().mockResolvedValue(
      new Response(JSON.stringify({ detail: { code: 'stale_revision' } }), {
        status: 409,
        headers: { 'Content-Type': 'application/json' },
      }),
    )
    const client = createApiClient('http://127.0.0.1:8765', fetcher)

    const request = client.updateChapter('chapter-1', {
      title: '雾港来信',
      canon_text: '正文',
      expected_revision: 0,
    })

    await expect(request).rejects.toBeInstanceOf(ApiError)
    await expect(request).rejects.toMatchObject({
      status: 409,
      detail: { code: 'stale_revision' },
    })
  })

  it('throws a stable ApiError for a non-JSON error body', async () => {
    // A reverse proxy / gateway can return plain text or HTML. The client
    // must reject with ApiError (not a SyntaxError from response.json()).
    const fetcher = vi.fn().mockResolvedValue(
      new Response('Bad Gateway', {
        status: 502,
        headers: { 'Content-Type': 'text/plain' },
      }),
    )
    const client = createApiClient('http://127.0.0.1:8765', fetcher)

    const request = client.health()

    await expect(request).rejects.toBeInstanceOf(ApiError)
    await expect(request).rejects.not.toBeInstanceOf(SyntaxError)
    await expect(request).rejects.toMatchObject({ status: 502, detail: null })
  })

  it('throws a stable ApiError for an empty error body', async () => {
    const fetcher = vi.fn().mockResolvedValue(
      new Response(null, { status: 503 }),
    )
    const client = createApiClient('http://127.0.0.1:8765', fetcher)

    const request = client.health()

    await expect(request).rejects.toBeInstanceOf(ApiError)
    await expect(request).rejects.toMatchObject({ status: 503, detail: null })
  })
})
