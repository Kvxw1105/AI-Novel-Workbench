import { describe, expect, it } from 'vitest'

import type { DirectorRun, DirectorRunEvent } from './api/types'
import {
  isRunLive,
  isRunTerminal,
  latestEventSequence,
  mergeRunEvents,
  needsRunSnapshot,
  resumeCursor,
  runPhaseLabel,
} from './directorEvents'


function event(sequence: number, eventType: string): DirectorRunEvent {
  return {
    run_id: 'run-1',
    sequence,
    event_type: eventType as DirectorRunEvent['event_type'],
    chapter_id: null,
    chapter_number: null,
    payload: {},
    created_at: '2026-08-22T00:00:00Z',
  }
}


const run: DirectorRun = {
  id: 'run-1',
  project_id: 'project-1',
  status: 'running',
  requested_chapters: 3,
  completed_chapters: 1,
  next_chapter_number: 2,
  instruction: 'x',
  mode: 'auto',
  candidate_count: 2,
  min_overall_score: 0.7,
  max_provider_calls_per_chapter: 2,
  reject_on_warn: true,
  stop_reason: null,
  stop_request: null,
  last_event_sequence: 5,
  pending_approval: null,
  created_at: '2026-08-22T00:00:00Z',
  updated_at: '2026-08-22T00:00:00Z',
  steps: [],
}


describe('director run events', () => {
  it('merges events, deduping by sequence and keeping ascending order', () => {
    const existing = [event(1, 'run_started'), event(3, 'chapter_started')]
    // Overlap (seq 2 + 3 re-arrive) plus new ones, out of order.
    const incoming = [event(5, 'paused'), event(2, 'token'), event(3, 'chapter_started')]

    const merged = mergeRunEvents(existing, incoming)

    expect(merged.map(item => item.sequence)).toEqual([1, 2, 3, 5])
  })

  it('returns the existing list unchanged when nothing arrives', () => {
    const existing = [event(1, 'run_started')]
    expect(mergeRunEvents(existing, [])).toBe(existing)
  })

  it('tracks the highest sequence and computes a safe resume cursor', () => {
    const events = [event(1, 'run_started'), event(4, 'committed')]
    expect(latestEventSequence(events)).toBe(4)
    // The run cursor may already be ahead of what we received.
    expect(resumeCursor(run, events)).toBe(5)
    expect(resumeCursor(null, events)).toBe(4)
  })

  it('knows when a run is over', () => {
    expect(isRunTerminal('completed')).toBe(true)
    expect(isRunTerminal('cancelled')).toBe(true)
    expect(isRunTerminal('failed')).toBe(true)
    expect(isRunTerminal('paused')).toBe(false)
    expect(isRunTerminal('running')).toBe(false)
    expect(isRunLive({ ...run, status: 'completed' })).toBe(false)
    expect(isRunLive(run)).toBe(true)
  })

  it('flags snapshot-carrying event types', () => {
    expect(needsRunSnapshot('committed')).toBe(true)
    expect(needsRunSnapshot('paused')).toBe(true)
    expect(needsRunSnapshot('awaiting_approval')).toBe(true)
    expect(needsRunSnapshot('token')).toBe(false)
  })

  it('labels the phase, honoring a pending boundary stop', () => {
    expect(runPhaseLabel(null)).toBe('未启动')
    expect(runPhaseLabel(run)).toBe('写作中')
    expect(runPhaseLabel({ ...run, stop_request: 'pause' })).toBe('正在停止')
    expect(runPhaseLabel({ ...run, stop_request: 'cancel' })).toBe('正在取消')
    expect(runPhaseLabel({ ...run, status: 'awaiting_approval' })).toBe('等待审阅')
    expect(runPhaseLabel({ ...run, status: 'paused', stop_reason: 'user_paused' }))
      .toBe('已暂停 · 作者暂停')
    expect(runPhaseLabel({ ...run, status: 'completed' })).toBe('已完成')
    expect(runPhaseLabel({ ...run, status: 'advancing' })).toBe('恢复中')
  })
})