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


const blueprintCandidate = {
  id: 'blueprint-candidate-1',
  project_id: 'project-1',
  premise: '一艘失踪三年的科考船，突然开始向港口发送只属于一名调查员的私人记忆。',
  characters: [{ name: '沈砚', role: '主角', summary: '负责接收记忆的调查员。' }],
  world_rules: ['记忆无法伪造'],
  chapter_plans: [{ number: 1, title: '雾港来信', summary: '第一封信抵达港口。' }],
  source_text: '# 烬海回声\n',
  source_format: 'markdown' as const,
  status: 'pending' as const,
  created_at: '2026-08-10T00:00:00Z',
  accepted_at: null,
}


const blueprint = {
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
  created_at: '2026-08-10T00:00:00Z',
  updated_at: '2026-08-10T00:00:00Z',
}


const stateCandidate = {
  id: 'state-candidate-1',
  project_id: 'project-1',
  chapter_id: 'chapter-1',
  chapter_revision: 1,
  source_commit_id: 'commit-1',
  state: {
    characters: [{ name: '沈砚', knowledge: '负责接收记忆的调查员。' }],
    world_facts: ['记忆无法伪造'],
    plot_threads: ['调查船的失踪'],
    foreshadows: ['预感风暴将至'],
  },
  status: 'pending' as const,
  created_at: '2026-08-10T00:02:00Z',
  accepted_at: null,
}


const appliedState = {
  id: 'applied-state-1',
  project_id: 'project-1',
  version: 1,
  state: stateCandidate.state,
  source_candidate_id: 'state-candidate-1',
  source_chapter_id: 'chapter-1',
  source_chapter_revision: 1,
  source_commit_id: 'commit-1',
  created_at: '2026-08-10T00:03:00Z',
  updated_at: '2026-08-10T00:03:00Z',
  stale: false,
}


describe('local creation API client', () => {
  it('reads the safe provider readiness contract', async () => {
    const readiness = {
      status: 'ready' as const,
      model: { provider: 'openai-compatible', configured: true, config_required: true },
      checks: { database: 'ok' as const, model_config: 'ok' as const },
    }
    const fetcher = vi.fn().mockResolvedValue(
      new Response(JSON.stringify(readiness), { status: 200 }),
    )
    const client = createApiClient('http://127.0.0.1:8765', fetcher)

    await expect(client.readiness()).resolves.toEqual(readiness)
    expect(fetcher).toHaveBeenCalledWith(
      'http://127.0.0.1:8765/api/readiness',
      expect.objectContaining({ headers: expect.any(Headers) }),
    )
  })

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

  it('generates a blueprint candidate from pasted outline text', async () => {
    const fetcher = vi.fn().mockResolvedValue(
      new Response(JSON.stringify(blueprintCandidate), { status: 201 }),
    )
    const client = createApiClient('http://127.0.0.1:8765', fetcher)

    await expect(
      client.generateBlueprintCandidate('project-1', '# 烬海回声\n', 'markdown'),
    ).resolves.toEqual(blueprintCandidate)
    expect(fetcher).toHaveBeenCalledWith(
      'http://127.0.0.1:8765/api/projects/project-1/blueprint-candidates',
      expect.objectContaining({
        method: 'POST',
        body: JSON.stringify({ source_text: '# 烬海回声\n', source_format: 'markdown' }),
      }),
    )
  })

  it('lists the blueprint candidates of a project', async () => {
    const fetcher = vi.fn().mockResolvedValue(
      new Response(JSON.stringify([blueprintCandidate]), { status: 200 }),
    )
    const client = createApiClient('http://127.0.0.1:8765', fetcher)

    await expect(client.listBlueprintCandidates('project-1')).resolves.toEqual([blueprintCandidate])
    expect(fetcher).toHaveBeenCalledWith(
      'http://127.0.0.1:8765/api/projects/project-1/blueprint-candidates',
      expect.any(Object),
    )
  })

  it('accepts a blueprint candidate into the formal blueprint', async () => {
    const accepted = {
      blueprint,
      candidate: { ...blueprintCandidate, status: 'accepted', accepted_at: '2026-08-10T00:01:00Z' },
    }
    const fetcher = vi.fn().mockResolvedValue(
      new Response(JSON.stringify(accepted), { status: 200 }),
    )
    const client = createApiClient('http://127.0.0.1:8765', fetcher)

    await expect(client.acceptBlueprintCandidate('blueprint-candidate-1')).resolves.toEqual(accepted)
    expect(fetcher).toHaveBeenCalledWith(
      'http://127.0.0.1:8765/api/blueprint-candidates/blueprint-candidate-1/accept',
      expect.objectContaining({ method: 'POST' }),
    )
  })

  it('rejects a blueprint candidate without touching the blueprint', async () => {
    const rejected = { ...blueprintCandidate, status: 'rejected', accepted_at: null }
    const fetcher = vi.fn().mockResolvedValue(
      new Response(JSON.stringify(rejected), { status: 200 }),
    )
    const client = createApiClient('http://127.0.0.1:8765', fetcher)

    await expect(client.rejectBlueprintCandidate('blueprint-candidate-1')).resolves.toEqual(rejected)
    expect(fetcher).toHaveBeenCalledWith(
      'http://127.0.0.1:8765/api/blueprint-candidates/blueprint-candidate-1/reject',
      expect.objectContaining({ method: 'POST' }),
    )
  })

  it('loads the applied blueprint of a project', async () => {
    const fetcher = vi.fn().mockResolvedValue(
      new Response(JSON.stringify(blueprint), { status: 200 }),
    )
    const client = createApiClient('http://127.0.0.1:8765', fetcher)

    await expect(client.getBlueprint('project-1')).resolves.toEqual(blueprint)
    expect(fetcher).toHaveBeenCalledWith(
      'http://127.0.0.1:8765/api/projects/project-1/blueprint',
      expect.any(Object),
    )
  })

  it('maps a missing blueprint to a 404 ApiError', async () => {
    const fetcher = vi.fn().mockResolvedValue(
      new Response(JSON.stringify({ detail: { code: 'blueprint_not_found' } }), {
        status: 404,
        headers: { 'Content-Type': 'application/json' },
      }),
    )
    const client = createApiClient('http://127.0.0.1:8765', fetcher)

    const request = client.getBlueprint('project-1')

    await expect(request).rejects.toBeInstanceOf(ApiError)
    await expect(request).rejects.toMatchObject({
      status: 404,
      detail: { code: 'blueprint_not_found' },
    })
  })

it('generates a narrative state candidate for a chapter', async () => {
    const fetcher = vi.fn().mockResolvedValue(
      new Response(JSON.stringify(stateCandidate), { status: 201 }),
    )
    const client = createApiClient('http://127.0.0.1:8765', fetcher)

    await expect(client.generateStateCandidate('chapter-1')).resolves.toEqual(stateCandidate)
    expect(fetcher).toHaveBeenCalledWith(
      'http://127.0.0.1:8765/api/chapters/chapter-1/state-candidates',
      expect.objectContaining({ method: 'POST' }),
    )
  })

  it('lists the state candidates of a project', async () => {
    const fetcher = vi.fn().mockResolvedValue(
      new Response(JSON.stringify([stateCandidate]), { status: 200 }),
    )
    const client = createApiClient('http://127.0.0.1:8765', fetcher)

    await expect(client.listStateCandidates('project-1')).resolves.toEqual([stateCandidate])
    expect(fetcher).toHaveBeenCalledWith(
      'http://127.0.0.1:8765/api/projects/project-1/state-candidates',
      expect.any(Object),
    )
  })

  it('accepts a state candidate into the applied narrative state', async () => {
    const accepted = {
      applied_state: appliedState,
      candidate: { ...stateCandidate, status: 'accepted', accepted_at: '2026-08-10T00:04:00Z' },
    }
    const fetcher = vi.fn().mockResolvedValue(
      new Response(JSON.stringify(accepted), { status: 200 }),
    )
    const client = createApiClient('http://127.0.0.1:8765', fetcher)

    await expect(client.acceptStateCandidate('state-candidate-1')).resolves.toEqual(accepted)
    expect(fetcher).toHaveBeenCalledWith(
      'http://127.0.0.1:8765/api/state-candidates/state-candidate-1/accept',
      expect.objectContaining({ method: 'POST' }),
    )
  })

  it('rejects a state candidate without touching the applied state', async () => {
    const rejected = { ...stateCandidate, status: 'rejected' }
    const fetcher = vi.fn().mockResolvedValue(
      new Response(JSON.stringify(rejected), { status: 200 }),
    )
    const client = createApiClient('http://127.0.0.1:8765', fetcher)

    await expect(client.rejectStateCandidate('state-candidate-1')).resolves.toEqual(rejected)
    expect(fetcher).toHaveBeenCalledWith(
      'http://127.0.0.1:8765/api/state-candidates/state-candidate-1/reject',
      expect.objectContaining({ method: 'POST' }),
    )
  })

  it('loads the applied narrative state of a project', async () => {
    const fetcher = vi.fn().mockResolvedValue(
      new Response(JSON.stringify(appliedState), { status: 200 }),
    )
    const client = createApiClient('http://127.0.0.1:8765', fetcher)

    await expect(client.getAppliedState('project-1')).resolves.toEqual(appliedState)
    expect(fetcher).toHaveBeenCalledWith(
      'http://127.0.0.1:8765/api/projects/project-1/applied-state',
      expect.any(Object),
    )
  })

  it('maps a non-pending state candidate to a 409 ApiError', async () => {
    const fetcher = vi.fn().mockResolvedValue(
      new Response(JSON.stringify({
        detail: { code: 'state_candidate_not_pending', candidate_id: 'state-candidate-1', status: 'accepted' },
      }), {
        status: 409,
        headers: { 'Content-Type': 'application/json' },
      }),
    )
    const client = createApiClient('http://127.0.0.1:8765', fetcher)

    const request = client.acceptStateCandidate('state-candidate-1')

    await expect(request).rejects.toBeInstanceOf(ApiError)
    await expect(request).rejects.toMatchObject({
      status: 409,
      detail: { code: 'state_candidate_not_pending' },
    })
  })

  it('maps a transitively stale state candidate to a 409 ApiError', async () => {
    const fetcher = vi.fn().mockResolvedValue(
      new Response(JSON.stringify({
        detail: { code: 'state_candidate_stale', candidate_id: 'state-candidate-1' },
      }), {
        status: 409,
        headers: { 'Content-Type': 'application/json' },
      }),
    )
    const client = createApiClient('http://127.0.0.1:8765', fetcher)

    const request = client.acceptStateCandidate('state-candidate-1')

    await expect(request).rejects.toBeInstanceOf(ApiError)
    await expect(request).rejects.toMatchObject({
      status: 409,
      detail: { code: 'state_candidate_stale' },
    })
  })

  describe('candidate batch API', () => {
    const batchCandidate = {
      id: 'candidate-b0',
      chapter_id: 'chapter-1',
      instruction: '推进未知威胁，并保持当前视角与克制悬疑语气',
      content: '作者正文\n\n雾里的广播再次响起。',
      source_revision: 2,
      status: 'pending' as const,
      created_at: '2026-08-10T00:03:00Z',
      accepted_at: null,
      index_in_batch: 0,
      metrics: null,
    }

    const batch = {
      chapter_id: 'chapter-1',
      source_revision: 2,
      requested_count: 2,
      calls_made: 2,
      provider_name: 'deterministic-local',
      batch_fingerprint: 'a1b2c3d4e5f60718',
      warnings: ['模型为确定性本地模式，质量评价为启发式。'],
      candidates: [batchCandidate, { ...batchCandidate, id: 'candidate-b1', index_in_batch: 1 }],
    }

    it('generates a batch of candidates with the requested count', async () => {
      const fetcher = vi.fn().mockResolvedValue(
        new Response(JSON.stringify(batch), { status: 200 }),
      )
      const client = createApiClient('http://127.0.0.1:8765', fetcher)

      await expect(
        client.generateCandidates('chapter-1', '推进未知威胁，并保持当前视角与克制悬疑语气', 2),
      ).resolves.toEqual(batch)
      expect(fetcher).toHaveBeenCalledWith(
        'http://127.0.0.1:8765/api/chapters/chapter-1/candidates/batch',
        expect.objectContaining({
          method: 'POST',
          body: JSON.stringify({ instruction: '推进未知威胁，并保持当前视角与克制悬疑语气', count: 2 }),
        }),
      )
    })

    it('lists the candidates of a chapter with their batch context and metrics', async () => {
      const listItem = {
        candidate: batchCandidate,
        context: {
          batch_fingerprint: batch.batch_fingerprint,
          index_in_batch: 0,
          requested_count: 2,
          provider_name: 'deterministic-local',
          calls_made: 2,
          instruction: '推进未知威胁，并保持当前视角与克制悬疑语气',
          created_at: '2026-08-10T00:03:00Z',
        },
        metrics: {
          evaluator_version: '1.0.0',
          is_heuristic: true,
          disclaimer: '启发式机械质量评价，不构成文学判断。',
          overall_score: 0.7,
          dimensions: [{
            name: 'length',
            score: 0.9,
            status: 'pass',
            detail: '续写长度合理。',
            evidence: {},
          }],
          issues: [],
          evaluated_at: '2026-08-10T00:03:01Z',
        },
      }
      const fetcher = vi.fn().mockResolvedValue(
        new Response(JSON.stringify([listItem]), { status: 200 }),
      )
      const client = createApiClient('http://127.0.0.1:8765', fetcher)

      await expect(client.listChapterCandidates('chapter-1')).resolves.toEqual([listItem])
      expect(fetcher).toHaveBeenCalledWith(
        'http://127.0.0.1:8765/api/chapters/chapter-1/candidates',
        expect.any(Object),
      )
    })

    it('rejects a candidate through the reject endpoint', async () => {
      const rejected = { ...batchCandidate, status: 'rejected' }
      const fetcher = vi.fn().mockResolvedValue(
        new Response(JSON.stringify(rejected), { status: 200 }),
      )
      const client = createApiClient('http://127.0.0.1:8765', fetcher)

      await expect(client.rejectCandidate('candidate-b0')).resolves.toEqual(rejected)
      expect(fetcher).toHaveBeenCalledWith(
        'http://127.0.0.1:8765/api/candidates/candidate-b0/reject',
        expect.objectContaining({ method: 'POST' }),
      )
    })

    it('maps a failed batch generation to an ApiError with structured detail', async () => {
      const fetcher = vi.fn().mockResolvedValue(
        new Response(JSON.stringify({
          detail: { code: 'model_unavailable', message: '模型暂时不可用', calls_attempted: 1, requested_count: 2 },
        }), {
          status: 502,
          headers: { 'Content-Type': 'application/json' },
        }),
      )
      const client = createApiClient('http://127.0.0.1:8765', fetcher)

      const request = client.generateCandidates('chapter-1', '推进未知威胁', 2)

      await expect(request).rejects.toBeInstanceOf(ApiError)
      await expect(request).rejects.toMatchObject({
        status: 502,
        detail: { code: 'model_unavailable', calls_attempted: 1, requested_count: 2 },
      })
    })

    it('maps a 409 reject conflict to an ApiError with candidate status', async () => {
      const fetcher = vi.fn().mockResolvedValue(
        new Response(JSON.stringify({
          detail: { code: 'candidate_not_pending', candidate_id: 'candidate-b0', status: 'accepted' },
        }), {
          status: 409,
          headers: { 'Content-Type': 'application/json' },
        }),
      )
      const client = createApiClient('http://127.0.0.1:8765', fetcher)

      const request = client.rejectCandidate('candidate-b0')

      await expect(request).rejects.toBeInstanceOf(ApiError)
      await expect(request).rejects.toMatchObject({
        status: 409,
        detail: { code: 'candidate_not_pending', candidate_id: 'candidate-b0', status: 'accepted' },
      })
    })
  })
})

describe('cross-origin intent header', () => {
  it('attaches the X-Requested-With intent header to mutating requests', async () => {
    const fetcher = vi.fn().mockResolvedValue(
      new Response(JSON.stringify(project), { status: 201 }),
    )
    const client = createApiClient('http://127.0.0.1:8765', fetcher)

    await client.createProject({
      title: '烬海回声',
      premise: '失踪科考船发送调查员的私人记忆',
      genre: '近未来悬疑',
    })

    const init = fetcher.mock.calls[0][1] as RequestInit
    const headers = new Headers(init.headers)
    expect(headers.get('X-Requested-With')).toBe('ai-novel-workbench')
  })

  it('attaches the intent header to read requests as well', async () => {
    const fetcher = vi.fn().mockResolvedValue(
      new Response(JSON.stringify({ status: 'ok', storage: 'sqlite', model_provider: 'deterministic-local' }), { status: 200 }),
    )
    const client = createApiClient('http://127.0.0.1:8765', fetcher)

    await client.health()

    const init = fetcher.mock.calls[0][1] as RequestInit
    const headers = new Headers(init.headers)
    expect(headers.get('X-Requested-With')).toBe('ai-novel-workbench')
    expect(headers.get('Content-Type')).toBeNull()
  })
})


describe('automatic director step API', () => {
  const metricsPayload = {
    evaluator_version: '1.0.0',
    is_heuristic: true,
    disclaimer: '启发式机械质量评价，不构成文学判断。',
    overall_score: 0.95,
    dimensions: [{
      name: 'length',
      score: 0.9,
      status: 'pass' as const,
      detail: '续写长度合理。',
      evidence: {},
    }],
    issues: [],
    sampled: false,
    sampled_input_chars: 0,
    evaluated_at: '2026-08-10T00:03:01Z',
  }

  const evidence = (id: string, index: number, overall: number, codes: string[], eligible: boolean) => ({
    candidate: { ...candidate, id },
    index_in_batch: index,
    metrics: { ...metricsPayload, overall_score: overall },
    overall_score: overall,
    dimension_statuses: { length: 'pass' },
    fail_dimensions: [],
    warn_dimensions: [],
    rejection_codes: codes,
    eligible,
  })

  const committed = {
    status: 'committed' as const,
    reason: { code: 'winner_selected', detail: '从 2 个合格候选中选出得分最高者（overall 0.950）。' },
    chapter_id: 'chapter-1',
    mode: 'rules' as const,
    batch_id: 'batch-director-1',
    source_revision: 2,
    requested_count: 2,
    calls_made: 2,
    provider_name: 'deterministic-local',
    min_overall_score: 0.7,
    max_provider_calls: 2,
    reject_on_warn: true,
    selected_candidate_id: 'candidate-d1',
    candidate_evidence: [
      evidence('candidate-d0', 0, 0.8, [], true),
      evidence('candidate-d1', 1, 0.95, [], true),
    ],
    accept: {
      chapter: { ...project.chapters[0], canon_text: '雾里的广播再次响起。', revision: 3 },
      candidate: { ...candidate, status: 'accepted', accepted_at: '2026-08-10T00:03:02Z' },
      commit: {
        id: 'commit-d1', chapter_id: 'chapter-1', candidate_id: 'candidate-d1',
        chapter_revision: 3, rollback_text: '', committed_text: '雾里的广播再次响起。',
        created_at: '2026-08-10T00:03:02Z',
      },
      state_snapshot: {
        id: 'state-d1', project_id: 'project-1', chapter_id: 'chapter-1', chapter_revision: 3,
        created_at: '2026-08-10T00:03:02Z',
        state: { chapter_revision: 3, word_count: 11, active_characters: [], introduced_facts: ['广播再次响起'] },
      },
      state_candidate: null,
    },
    state: null,
  }

  const paused = {
    status: 'paused' as const,
    reason: { code: 'no_eligible_candidate', detail: '无合格候选（below_threshold×2），候选已保留为 pending，Canon 未改动。' },
    chapter_id: 'chapter-1',
    mode: 'rules' as const,
    batch_id: 'batch-director-p1',
    source_revision: 1,
    requested_count: 2,
    calls_made: 2,
    provider_name: 'deterministic-local',
    min_overall_score: 0.7,
    max_provider_calls: 2,
    reject_on_warn: true,
    selected_candidate_id: null,
    candidate_evidence: [
      evidence('candidate-p0', 0, 0.55, ['below_threshold'], false),
      evidence('candidate-p1', 1, 0.6, ['below_threshold'], false),
    ],
    accept: null,
    state: null,
  }

  it('runs a director step with the visible policy body', async () => {
    const fetcher = vi.fn().mockResolvedValue(
      new Response(JSON.stringify(committed), { status: 200 }),
    )
    const client = createApiClient('http://127.0.0.1:8765', fetcher)

    await expect(client.runDirectorStep('chapter-1', {
      mode: 'rules',
      instruction: '推进未知威胁，并保持当前视角与克制悬疑语气',
      candidate_count: 2,
      min_overall_score: 0.7,
      max_provider_calls: 2,
      reject_on_warn: true,
    })).resolves.toEqual(committed)
    expect(fetcher).toHaveBeenCalledWith(
      'http://127.0.0.1:8765/api/chapters/chapter-1/director-step',
      expect.objectContaining({
        method: 'POST',
        body: JSON.stringify({
          mode: 'rules',
          instruction: '推进未知威胁，并保持当前视角与克制悬疑语气',
          candidate_count: 2,
          min_overall_score: 0.7,
          max_provider_calls: 2,
          reject_on_warn: true,
        }),
      }),
    )
  })

  it('reads a paused director step with per-candidate audit evidence', async () => {
    const fetcher = vi.fn().mockResolvedValue(
      new Response(JSON.stringify(paused), { status: 200 }),
    )
    const client = createApiClient('http://127.0.0.1:8765', fetcher)

    await expect(client.runDirectorStep('chapter-1', {
      mode: 'auto',
      instruction: '推进未知威胁',
      candidate_count: 2,
      min_overall_score: 0.6,
      max_provider_calls: 2,
      reject_on_warn: false,
    })).resolves.toEqual(paused)
    expect(fetcher).toHaveBeenCalledWith(
      'http://127.0.0.1:8765/api/chapters/chapter-1/director-step',
      expect.any(Object),
    )
  })

  it('attaches the intent header to director step requests', async () => {
    const fetcher = vi.fn().mockResolvedValue(
      new Response(JSON.stringify(paused), { status: 200 }),
    )
    const client = createApiClient('http://127.0.0.1:8765', fetcher)

    await client.runDirectorStep('chapter-1', {
      mode: 'rules',
      instruction: 'x',
      candidate_count: 2,
      min_overall_score: 0.7,
      max_provider_calls: 2,
      reject_on_warn: true,
    })

    const init = fetcher.mock.calls[0][1] as RequestInit
    const headers = new Headers(init.headers)
    expect(headers.get('X-Requested-With')).toBe('ai-novel-workbench')
    expect(headers.get('Content-Type')).toBe('application/json')
  })

  it('maps a budget-exceeded director step to a 400 ApiError', async () => {
    const fetcher = vi.fn().mockResolvedValue(
      new Response(JSON.stringify({
        detail: {
          code: 'budget_exceeded',
          candidate_count: 3,
          max_provider_calls: 2,
          message: '候选数量超出模型调用预算，未发起任何模型调用。',
        },
      }), {
        status: 400,
        headers: { 'Content-Type': 'application/json' },
      }),
    )
    const client = createApiClient('http://127.0.0.1:8765', fetcher)

    const request = client.runDirectorStep('chapter-1', {
      mode: 'rules',
      instruction: 'x',
      candidate_count: 3,
      min_overall_score: 0.7,
      max_provider_calls: 2,
      reject_on_warn: true,
    })

    await expect(request).rejects.toBeInstanceOf(ApiError)
    await expect(request).rejects.toMatchObject({
      status: 400,
      detail: { code: 'budget_exceeded', candidate_count: 3, max_provider_calls: 2 },
    })
  })
})


describe('bounded director run API', () => {
  const run = {
    id: 'run-1', project_id: 'project-1', status: 'running' as const,
    requested_chapters: 3, completed_chapters: 0, next_chapter_number: 1,
    instruction: '推进主线', mode: 'auto' as const, candidate_count: 2,
    min_overall_score: 0.6, max_provider_calls_per_chapter: 2,
    reject_on_warn: false, stop_reason: null,
    created_at: '2026-08-22T00:00:00Z', updated_at: '2026-08-22T00:00:00Z', steps: [],
  }

  it('creates, reads, advances, pauses, resumes, and cancels a run', async () => {
    const fetcher = vi.fn().mockImplementation(async () =>
      new Response(JSON.stringify(run), { status: 200 }))
    const client = createApiClient('http://127.0.0.1:8765', fetcher)

    await client.createDirectorRun('project-1', {
      chapter_count: 3, instruction: '推进主线', mode: 'auto', candidate_count: 2,
      min_overall_score: 0.6, max_provider_calls_per_chapter: 2, reject_on_warn: false,
    })
    await client.getDirectorRun('run-1')
    await client.advanceDirectorRun('run-1')
    await client.pauseDirectorRun('run-1')
    await client.resumeDirectorRun('run-1')
    await client.cancelDirectorRun('run-1')

    expect(fetcher.mock.calls.map(call => [call[0], (call[1] as RequestInit).method])).toEqual([
      ['http://127.0.0.1:8765/api/projects/project-1/director-runs', 'POST'],
      ['http://127.0.0.1:8765/api/director-runs/run-1', undefined],
      ['http://127.0.0.1:8765/api/director-runs/run-1/advance', 'POST'],
      ['http://127.0.0.1:8765/api/director-runs/run-1/pause', 'POST'],
      ['http://127.0.0.1:8765/api/director-runs/run-1/resume', 'POST'],
      ['http://127.0.0.1:8765/api/director-runs/run-1/cancel', 'POST'],
    ])
  })
})

describe('streaming candidate generation', () => {
  const sseHeaders = { 'Content-Type': 'text/event-stream' }

  it('parses SSE tokens and resolves with the finished candidate', async () => {
    const sse = [
      'data: {"event":"token","text":"雾里"}\n\n',
      'data: {"event":"token","text":"的广播再次响起"}\n\n',
      `data: {"event":"done","candidate":${JSON.stringify(candidate)}}\n\n`,
    ].join('')
    const fetcher = vi.fn().mockResolvedValue(
      new Response(sse, { status: 200, headers: sseHeaders }),
    )
    const client = createApiClient('http://127.0.0.1:8765', fetcher)
    const tokens: string[] = []

    const result = await client.streamCandidate(
      'chapter-1',
      '推进未知威胁',
      text => tokens.push(text),
    )

    expect(tokens).toEqual(['雾里', '的广播再次响起'])
    expect(result).toEqual(candidate)
    expect(fetcher).toHaveBeenCalledWith(
      'http://127.0.0.1:8765/api/chapters/chapter-1/candidates/stream',
      expect.objectContaining({
        method: 'POST',
        body: JSON.stringify({ instruction: '推进未知威胁' }),
      }),
    )
  })

  it('handles tokens split across network chunks', async () => {
    // Simulate a stream that arrives in two separate reads, with a boundary
    // cutting through a token event.
    const chunkOne = 'data: {"event":"token","text":"雾里的广播"}\n'
    const chunkTwo = 'data: {"event":"done","candidate":' + JSON.stringify(candidate) + '}\n\n'
    const body = new ReadableStream({
      start(controller) {
        controller.enqueue(new TextEncoder().encode(chunkOne))
        controller.enqueue(new TextEncoder().encode(chunkTwo))
        controller.close()
      },
    })
    const fetcher = vi.fn().mockResolvedValue(
      new Response(body, { status: 200, headers: sseHeaders }),
    )
    const client = createApiClient('http://127.0.0.1:8765', fetcher)
    const tokens: string[] = []

    const result = await client.streamCandidate('chapter-1', 'x', text => tokens.push(text))

    expect(tokens).toEqual(['雾里的广播'])
    expect(result).toEqual(candidate)
  })

  it('rejects with an ApiError on an error event', async () => {
    const sse = 'data: {"event":"error","code":"model_unavailable","message":"模型生成中断。"}\n\n'
    const fetcher = vi.fn().mockResolvedValue(
      new Response(sse, { status: 200, headers: sseHeaders }),
    )
    const client = createApiClient('http://127.0.0.1:8765', fetcher)

    await expect(
      client.streamCandidate('chapter-1', '推进未知威胁', () => {}),
    ).rejects.toMatchObject({ status: 502 })
  })

  it('rejects a non-ok response before reading the stream', async () => {
    const fetcher = vi.fn().mockResolvedValue(
      new Response(JSON.stringify({ detail: { code: 'not_found' } }), {
        status: 404,
        headers: { 'Content-Type': 'application/json' },
      }),
    )
    const client = createApiClient('http://127.0.0.1:8765', fetcher)

    await expect(
      client.streamCandidate('missing', '推进未知威胁', () => {}),
    ).rejects.toMatchObject({ status: 404 })
  })

  it('aborting the signal aborts the read', async () => {
    const fetcher = vi.fn().mockImplementation((_input: string, init?: RequestInit) =>
      Promise.resolve(new Response(new ReadableStream({
        start(controller) {
          controller.enqueue(new TextEncoder().encode('data: {"event":"token","text":"雾"}\n\n'))
          // Keep the stream open until aborted; abort surfaces as a read
          // error carrying the AbortError, exactly like a real fetch.
          init?.signal?.addEventListener('abort', () => controller.error(new DOMException('aborted', 'AbortError')))
        },
      }), { status: 200, headers: sseHeaders })),
    )
    const client = createApiClient('http://127.0.0.1:8765', fetcher)
    const abort = new AbortController()

    const pending = client.streamCandidate('chapter-1', 'x', () => {}, abort.signal)
    abort.abort()

    await expect(pending).rejects.toMatchObject({ name: 'AbortError' })
  })
})

describe('director run event subscription', () => {
  const sseHeaders = { 'Content-Type': 'text/event-stream' }
  const eventPayload = (sequence: number, eventType: string) => ({
    run_id: 'run-1',
    sequence,
    event_type: eventType,
    chapter_id: null,
    chapter_number: null,
    payload: {},
    created_at: '2026-08-22T00:00:00Z',
  })

  it('replays events after the cursor and forwards them in order', async () => {
    const sse = [
      `data: ${JSON.stringify(eventPayload(3, 'committed'))}\n\n`,
      `data: ${JSON.stringify(eventPayload(4, 'state_updated'))}\n\n`,
    ].join('')
    const fetcher = vi.fn().mockResolvedValue(
      new Response(sse, { status: 200, headers: sseHeaders }),
    )
    const client = createApiClient('http://127.0.0.1:8765', fetcher)
    const received: Array<{ sequence: number; event_type: string }> = []

    await client.directorRunEvents('run-1', 2, event => {
      received.push({ sequence: event.sequence, event_type: event.event_type })
    })

    expect(received).toEqual([
      { sequence: 3, event_type: 'committed' },
      { sequence: 4, event_type: 'state_updated' },
    ])
    expect(fetcher).toHaveBeenCalledWith(
      'http://127.0.0.1:8765/api/director-runs/run-1/events?after=2',
      expect.objectContaining({ method: 'GET' }),
    )
  })

  it('resolves quiet when the stream ends without events', async () => {
    const fetcher = vi.fn().mockResolvedValue(
      new Response('', { status: 200, headers: sseHeaders }),
    )
    const client = createApiClient('http://127.0.0.1:8765', fetcher)
    const received: unknown[] = []

    await client.directorRunEvents('run-1', 40, event => { received.push(event) })

    expect(received).toEqual([])
  })

  it('rejects a missing run as an ApiError before reading', async () => {
    const fetcher = vi.fn().mockResolvedValue(
      new Response(JSON.stringify({ detail: { code: 'not_found' } }), {
        status: 404,
        headers: { 'Content-Type': 'application/json' },
      }),
    )
    const client = createApiClient('http://127.0.0.1:8765', fetcher)

    await expect(
      client.directorRunEvents('missing', 0, () => {}),
    ).rejects.toMatchObject({ status: 404 })
  })

  it('aborts the read when the signal fires', async () => {
    const fetcher = vi.fn().mockImplementation((_input: string, init?: RequestInit) =>
      Promise.resolve(new Response(new ReadableStream({
        start(controller) {
          controller.enqueue(new TextEncoder().encode('data: {"run_id":"run-1","sequence":1,"event_type":"token","chapter_id":null,"chapter_number":null,"payload":{},"created_at":"x"}\n\n'))
          init?.signal?.addEventListener('abort', () =>
            controller.error(new DOMException('aborted', 'AbortError')))
        },
      }), { status: 200, headers: sseHeaders })),
    )
    const client = createApiClient('http://127.0.0.1:8765', fetcher)
    const abort = new AbortController()

    const pending = client.directorRunEvents('run-1', 0, () => {}, abort.signal)
    abort.abort()

    await expect(pending).rejects.toMatchObject({ name: 'AbortError' })
  })
})
