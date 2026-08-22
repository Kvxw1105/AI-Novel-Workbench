import { describe, expect, it } from 'vitest'
import type { DirectorStepResult } from './api/types'
import {
  DIRECTOR_THRESHOLDS,
  defaultDirectorPolicy,
  directorStepRequest,
  directorRunRequest,
  expectedProviderCalls,
  pausedStepToCandidateBatch,
  rejectionCodeLabel,
} from './director'


describe('director policy defaults', () => {
  it('keeps rules stricter than auto', () => {
    expect(defaultDirectorPolicy('rules')).toEqual({ min_overall_score: 0.7, reject_on_warn: true })
    expect(defaultDirectorPolicy('auto')).toEqual({ min_overall_score: 0.6, reject_on_warn: false })
  })

  it('mirrors the conservative candidate-count default', () => {
    expect(DIRECTOR_THRESHOLDS).toEqual([0.5, 0.6, 0.7, 0.8])
  })
})


describe('directorStepRequest', () => {
  it('builds a rules request with the provider budget pinned to the count', () => {
    expect(directorStepRequest('rules', '推进未知威胁', 2, { min_overall_score: 0.5, reject_on_warn: false }))
      .toEqual({
        mode: 'rules',
        instruction: '推进未知威胁',
        candidate_count: 2,
        min_overall_score: 0.5,
        max_provider_calls: 2,
        reject_on_warn: false,
      })
  })

  it('builds an auto request that keeps bounds valid for three candidates', () => {
    expect(directorStepRequest('auto', '推进未知威胁', 3, { min_overall_score: 0.6, reject_on_warn: false }))
      .toEqual({
        mode: 'auto',
        instruction: '推进未知威胁',
        candidate_count: 3,
        min_overall_score: 0.6,
        max_provider_calls: 3,
        reject_on_warn: false,
      })
  })

  it('reports the expected provider calls as the candidate count', () => {
    expect(expectedProviderCalls(2)).toBe(2)
    expect(expectedProviderCalls(3)).toBe(3)
  })
})

describe('directorRunRequest', () => {
  it('pins a bounded auto run to visible chapter and provider limits', () => {
    expect(directorRunRequest('推进主线', 4, 2, {
      min_overall_score: 0.6,
      reject_on_warn: false,
    })).toEqual({
      chapter_count: 4,
      instruction: '推进主线',
      mode: 'auto',
      candidate_count: 2,
      min_overall_score: 0.6,
      max_provider_calls_per_chapter: 2,
      reject_on_warn: false,
    })
  })
})


describe('pausedStepToCandidateBatch', () => {
  const candidateBase = {
    chapter_id: 'chapter-1',
    instruction: '推进未知威胁',
    content: '低分候选一。',
    source_revision: 3,
    status: 'pending' as const,
    created_at: '2026-08-10T00:03:00Z',
    accepted_at: null,
  }
  const metricsBase = {
    evaluator_version: '1.0.0',
    is_heuristic: true,
    disclaimer: '启发式机械质量评价，不构成文学判断。',
    dimensions: [],
    issues: [],
    sampled: false,
    sampled_input_chars: 0,
    evaluated_at: '2026-08-10T00:03:01Z',
  }

  const pausedResult: DirectorStepResult = {
    status: 'paused',
    reason: { code: 'no_eligible_candidate', detail: '无合格候选（below_threshold×2），候选已保留为 pending，Canon 未改动。' },
    chapter_id: 'chapter-1',
    mode: 'rules',
    batch_id: 'batch-director-p1',
    source_revision: 3,
    requested_count: 2,
    calls_made: 2,
    provider_name: 'deterministic-local',
    min_overall_score: 0.7,
    max_provider_calls: 2,
    reject_on_warn: true,
    selected_candidate_id: null,
    candidate_evidence: [
      {
        candidate: { ...candidateBase, id: 'candidate-p0' },
        index_in_batch: 0,
        metrics: { ...metricsBase, overall_score: 0.55 },
        overall_score: 0.55,
        dimension_statuses: { length: 'pass', continuity: 'warn' },
        fail_dimensions: [],
        warn_dimensions: ['continuity'],
        rejection_codes: ['below_threshold'],
        eligible: false,
      },
      {
        candidate: { ...candidateBase, id: 'candidate-p1' },
        index_in_batch: 1,
        metrics: { ...metricsBase, overall_score: 0.6 },
        overall_score: 0.6,
        dimension_statuses: { length: 'pass', continuity: 'fail' },
        fail_dimensions: ['continuity'],
        warn_dimensions: [],
        rejection_codes: ['dimension_fail', 'below_threshold'],
        eligible: false,
      },
    ],
    accept: null,
    state: null,
  }

  it('preserves the batch metadata and per-candidate audit values', () => {
    const batch = pausedStepToCandidateBatch(pausedResult)

    expect(batch.chapter_id).toBe('chapter-1')
    expect(batch.batch_id).toBe('batch-director-p1')
    expect(batch.source_revision).toBe(3)
    expect(batch.requested_count).toBe(2)
    expect(batch.calls_made).toBe(2)
    expect(batch.provider_name).toBe('deterministic-local')
    // The endpoint does not echo the server-side content fingerprint.
    expect(batch.batch_fingerprint).toBe('')
    // The pause reason is surfaced where the candidate UI shows warnings.
    expect(batch.warnings).toEqual(['无合格候选（below_threshold×2），候选已保留为 pending，Canon 未改动。'])

    expect(batch.candidates).toHaveLength(2)
    expect(batch.candidates[0].id).toBe('candidate-p0')
    expect(batch.candidates[0].index_in_batch).toBe(0)
    expect(batch.candidates[0].metrics?.overall_score).toBe(0.55)
    expect(batch.candidates[1].index_in_batch).toBe(1)
    expect(batch.candidates[1].metrics?.overall_score).toBe(0.6)
  })

  it('drops consumed and non-batch candidates so only pending ones are selectable', () => {
    const batch = pausedStepToCandidateBatch({
      ...pausedResult,
      candidate_evidence: [
        ...pausedResult.candidate_evidence,
        {
          candidate: { ...candidateBase, id: 'candidate-gone', status: 'accepted', accepted_at: '2026-08-10T00:03:02Z' },
          index_in_batch: 2,
          metrics: null,
          overall_score: null,
          dimension_statuses: {},
          fail_dimensions: [],
          warn_dimensions: [],
          rejection_codes: [],
          eligible: true,
        },
        {
          candidate: { ...candidateBase, id: 'candidate-loose' },
          index_in_batch: null,
          metrics: null,
          overall_score: null,
          dimension_statuses: {},
          fail_dimensions: [],
          warn_dimensions: [],
          rejection_codes: [],
          eligible: false,
        },
      ],
    })

    expect(batch.candidates.map(candidate => candidate.id)).toEqual(['candidate-p0', 'candidate-p1'])
  })

  it('renders known rejection codes as human labels', () => {
    expect(rejectionCodeLabel.below_threshold).toBe('低于阈值')
    expect(rejectionCodeLabel.dimension_fail).toBe('维度未达标')
  })
})
