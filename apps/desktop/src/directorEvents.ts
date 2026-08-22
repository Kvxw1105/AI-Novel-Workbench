import type { DirectorEventType, DirectorRun, DirectorRunEvent } from './api/types'


/** Statuses after which a run produces no new work and the event stream
 *  ends server-side. Paused runs are non-terminal (they can be resumed). */
export const TERMINAL_RUN_STATUSES: ReadonlyArray<string> = [
  'completed',
  'cancelled',
  'failed',
]


export function isRunTerminal(status: string): boolean {
  return TERMINAL_RUN_STATUSES.includes(status)
}


export function isRunLive(run: DirectorRun | null): boolean {
  return run !== null && !isRunTerminal(run.status)
}


/** Merge incoming events into the existing list. Dedup by sequence, keep
 *  ascending sequence order; works for both live tails and catch-up replays
 *  (an overlap simply re-asserts the same events). */
export function mergeRunEvents(
  existing: DirectorRunEvent[],
  incoming: DirectorRunEvent[],
): DirectorRunEvent[] {
  if (incoming.length === 0) return existing
  const bySequence = new Map<number, DirectorRunEvent>()
  for (const event of existing) bySequence.set(event.sequence, event)
  for (const event of incoming) bySequence.set(event.sequence, event)
  return [...bySequence.values()].sort((left, right) => left.sequence - right.sequence)
}


export function latestEventSequence(events: DirectorRunEvent[]): number {
  return events.reduce((max, event) => Math.max(max, event.sequence), 0)
}


/** The sequence a reconnect should resume from. The server replays every
 *  event with ``sequence > after``, so taking the max of the local ledger
 *  and the persisted run cursor is safe and loses nothing. */
export function resumeCursor(
  run: DirectorRun | null,
  events: DirectorRunEvent[],
): number {
  return Math.max(latestEventSequence(events), run?.last_event_sequence ?? 0)
}


/** Event types that carry a run-state transition worth re-fetching the run
 *  snapshot for (pending_approval / stop_request / status fields). */
const RUN_SNAPSHOT_EVENT_TYPES: ReadonlySet<DirectorEventType> = new Set([
  'chapter_started',
  'awaiting_approval',
  'committed',
  'state_updated',
  'pause_requested',
  'paused',
  'resumed',
  'completed',
  'cancelled',
  'failed',
  'candidate_rejected',
])


export function needsRunSnapshot(eventType: string): boolean {
  return RUN_SNAPSHOT_EVENT_TYPES.has(eventType as DirectorEventType)
}


export function reasonLabel(code: string | null | undefined): string {
  switch (code) {
    case 'user_paused': return '作者暂停'
    case 'user_cancelled': return '作者取消'
    case 'no_eligible_candidate': return '无合格候选'
    case 'budget_exceeded': return '超出调用预算'
    case 'stale_chapter_revision': return '正文已被作者修改'
    case 'candidate_rejected': return '候选被放弃'
    case 'winner_selected': return '自动采纳'
    case 'awaiting_approval': return '等待作者采纳'
    default: return code ?? '未知原因'
  }
}


/** Human phase label for the run panel. A pending boundary stop has priority
 *  ("正在停止" / "正在取消") so the author sees an explicit in-between
 *  state instead of ambiguity. */
export function runPhaseLabel(run: DirectorRun | null): string {
  if (!run) return '未启动'
  if (run.status === 'running' && run.stop_request) {
    return run.stop_request === 'cancel' ? '正在取消' : '正在停止'
  }
  switch (run.status) {
    case 'running': return '写作中'
    case 'awaiting_approval': return '等待审阅'
    case 'advancing': return '恢复中'
    case 'paused': return `已暂停 · ${reasonLabel(run.stop_reason)}`
    case 'completed': return '已完成'
    case 'cancelled': return '已取消'
    case 'failed': return '已失败'
    default: return run.status
  }
}