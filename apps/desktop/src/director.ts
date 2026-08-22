import type {
  CandidateBatch,
  DirectorMode,
  DirectorStepRequest,
  DirectorStepResult,
  DirectorRunRequest,
  GeneratorCandidate,
} from './api/types'


/** Thresholds offered in the director area; the backend accepts any value in
 *  [0, 1] but the UI only exposes these conservative steps. */
export const DIRECTOR_THRESHOLDS = [0.5, 0.6, 0.7, 0.8] as const

export type DirectorPolicy = {
  min_overall_score: number
  reject_on_warn: boolean
}


/** Default policy per mode. ``rules`` is deliberately stricter: it pauses on
 *  warnings; ``auto`` tolerates warnings so a one-chapter step can run with
 *  looser guardrails. Both stay conservative on the score floor. */
export function defaultDirectorPolicy(mode: DirectorMode): DirectorPolicy {
  return mode === 'rules'
    ? { min_overall_score: 0.7, reject_on_warn: true }
    : { min_overall_score: 0.6, reject_on_warn: false }
}


/** Build the exact request the backend expects. The provider-call budget is
 *  pinned to the candidate count: a batch always makes exactly
 *  ``candidate_count`` calls, so any smaller budget would be refused. */
export function directorStepRequest(
  mode: DirectorMode,
  instruction: string,
  candidateCount: number,
  policy: DirectorPolicy,
): DirectorStepRequest {
  return {
    mode,
    instruction,
    candidate_count: candidateCount,
    min_overall_score: policy.min_overall_score,
    max_provider_calls: candidateCount,
    reject_on_warn: policy.reject_on_warn,
  }
}

export function directorRunRequest(
  instruction: string,
  chapterCount: number,
  candidateCount: 2 | 3,
  policy: DirectorPolicy,
  mode: DirectorMode = 'auto',
): DirectorRunRequest {
  return {
    chapter_count: chapterCount,
    instruction,
    mode,
    candidate_count: candidateCount,
    min_overall_score: policy.min_overall_score,
    max_provider_calls_per_chapter: candidateCount,
    reject_on_warn: policy.reject_on_warn,
  }
}


/** The step always makes exactly ``candidateCount`` provider calls; this is
 *  shown to the user before the run starts. */
export function expectedProviderCalls(candidateCount: number): number {
  return candidateCount
}


/** Rebuild a reviewable candidate batch from a paused step's audit evidence.
 *
 *  The director-step payload intentionally omits the batch fingerprint (it is
 *  a server-side content hash) and does not echo free-form warnings, so the
 *  reconstructed batch carries an empty fingerprint and surfaces the pause
 *  reason as its warning. Every preserved field is the real server value:
 *  batch_id, index_in_batch, metrics, calls_made, provider and revision.
 *  Non-batch candidates (no index) and already-consumed ones are dropped so
 *  the user can only select candidates that are still pending server-side. */
export function pausedStepToCandidateBatch(result: DirectorStepResult): CandidateBatch {
  const candidates: GeneratorCandidate[] = result.candidate_evidence
    .filter(evidence => evidence.index_in_batch !== null && evidence.candidate.status === 'pending')
    .map(evidence => ({
      ...evidence.candidate,
      index_in_batch: evidence.index_in_batch as number,
      metrics: evidence.metrics,
    }))
  return {
    chapter_id: result.chapter_id,
    batch_id: result.batch_id ?? '',
    source_revision: result.source_revision ?? 0,
    requested_count: result.requested_count,
    calls_made: result.calls_made,
    provider_name: result.provider_name ?? '未知供应商',
    // Not echoed by the director-step endpoint; unused by the candidate UI.
    batch_fingerprint: '',
    warnings: [result.reason.detail],
    candidates,
  }
}


/** Human label for a pause/commit reason code. */
export const directorReasonLabel: Record<string, string> = {
  winner_selected: '自动采纳',
  no_eligible_candidate: '暂停 · 无合格候选',
  budget_exceeded: '暂停 · 超出调用预算',
}


/** Human label for a per-candidate rejection code. */
export const rejectionCodeLabel: Record<string, string> = {
  no_metrics: '无质量评价',
  invalid_metrics: '评价数据损坏',
  below_threshold: '低于阈值',
  dimension_fail: '维度未达标',
  warn_rejected: '警告即暂停',
}
