import { useState } from 'react'
import {
  AlertCircle, GitCommitHorizontal, LoaderCircle, RefreshCw, X,
} from 'lucide-react'

import { apiClient } from './api/client'
import type { AppliedState, Project, StateCandidate } from './api/types'
import type { WorkspaceAction } from './workspaceState'
import { diffNarrativeState } from './workspaceState'
import { messageFromError } from './errors'


type StateDialogProps = {
  projectId: string
  project: Project
  activeChapterId: string | null
  candidates: StateCandidate[]
  appliedState: AppliedState | null
  dispatch: (action: WorkspaceAction) => void
  onClose: () => void
}


function StateSummary({ appliedState, sourceChapterNumber }: {
  appliedState: AppliedState
  sourceChapterNumber: number | null
}) {
  const characters = appliedState.state.characters
  const worldFacts = appliedState.state.world_facts
  const plotThreads = appliedState.state.plot_threads
  const foreshadows = appliedState.state.foreshadows
  return <div className="state-summary">
    <div className="state-summary-head"><span>APPLIED · v{appliedState.version}</span><small>基于第 {sourceChapterNumber ?? '?'} 章 · r{appliedState.source_chapter_revision}</small></div>
    <div className="state-category"><b>角色</b><div className="state-chips">{characters.length ? characters.map(character => <i key={character.name}>{character.name}：{character.knowledge}</i>) : <span className="state-muted">无</span>}</div></div>
    <div className="state-category"><b>世界事实</b><div className="state-chips">{worldFacts.length ? worldFacts.map((fact, index) => <i key={index}>{fact}</i>) : <span className="state-muted">无</span>}</div></div>
    <div className="state-category"><b>情节线</b><div className="state-chips">{plotThreads.length ? plotThreads.map((thread, index) => <i key={index}>{thread}</i>) : <span className="state-muted">无</span>}</div></div>
    <div className="state-category"><b>伏笔</b><div className="state-chips">{foreshadows.length ? foreshadows.map((foreshadow, index) => <i key={index}>{foreshadow}</i>) : <span className="state-muted">无</span>}</div></div>
  </div>
}


function PendingDiff({ appliedState, pending }: {
  appliedState: AppliedState | null
  pending: StateCandidate
}) {
  const diff = diffNarrativeState(appliedState?.state ?? null, pending.state)
  const changedCharacters = diff.characters.filter(character => character.before !== character.after)
  const hasWorldChanges = diff.addedWorldFacts.length + diff.removedWorldFacts.length > 0
  const hasPlotChanges = diff.addedPlotThreads.length + diff.removedPlotThreads.length > 0
  const hasForeshadowChanges = diff.addedForeshadows.length + diff.removedForeshadows.length > 0
  return <div className="blueprint-preview">
    <div className="blueprint-note"><AlertCircle size={14} /><span>这仍是状态候选，尚未成为正式叙事状态。应用后版本自增，并记录来源章节与 Commit。</span></div>
    <div className="blueprint-section"><h3>角色知识 CHARACTERS</h3>
      {changedCharacters.length ? <div className="state-diff-list">{changedCharacters.map(character => (
        <div className="state-char-row" key={character.name}>
          <b>{character.name}</b>
          <span className="state-char-before">{character.before ?? '—'}</span>
          <span className="state-char-arrow">→</span>
          <span className="state-char-after">{character.after ?? '—'}</span>
        </div>
      ))}</div> : <p className="state-muted">角色知识无变化。</p>}
    </div>
    {hasWorldChanges && <div className="blueprint-section"><h3>世界事实 WORLD FACTS</h3><div className="state-diff-list">{diff.removedWorldFacts.map(item => <i className="minus" key={item}>− {item}</i>)}{diff.addedWorldFacts.map(item => <i className="plus" key={item}>+ {item}</i>)}</div></div>}
    {hasPlotChanges && <div className="blueprint-section"><h3>情节线 PLOT THREADS</h3><div className="state-diff-list">{diff.removedPlotThreads.map(item => <i className="minus" key={item}>− {item}</i>)}{diff.addedPlotThreads.map(item => <i className="plus" key={item}>+ {item}</i>)}</div></div>}
    {hasForeshadowChanges && <div className="blueprint-section"><h3>伏笔 FORESHADOWS</h3><div className="state-diff-list">{diff.removedForeshadows.map(item => <i className="minus" key={item}>− {item}</i>)}{diff.addedForeshadows.map(item => <i className="plus" key={item}>+ {item}</i>)}</div></div>}
  </div>
}


function StateDialog({ projectId, project, activeChapterId, candidates, appliedState, dispatch, onClose }: StateDialogProps) {
  const [applying, setApplying] = useState(false)
  const [regenerating, setRegenerating] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const pending = candidates.find(candidate => candidate.status === 'pending') ?? null
  const busy = applying || regenerating
  const sourceChapterNumber = appliedState
    ? project.chapters.find(chapter => chapter.id === appliedState.source_chapter_id)?.number ?? null
    : null

  const applyCandidate = async () => {
    if (!pending || applying) return
    dispatch({ type: 'stateApplyStarted' })
    setApplying(true)
    setError(null)
    try {
      const result = await apiClient.acceptStateCandidate(pending.id)
      dispatch({ type: 'stateApplied', projectId, result })
    } catch (caught) {
      setError(messageFromError(caught))
    } finally {
      setApplying(false)
    }
  }

  const rejectCandidate = async () => {
    if (!pending || applying) return
    // The backend rejection is best-effort: even when it fails the local
    // candidate is dropped from the pending flow.
    try {
      await apiClient.rejectStateCandidate(pending.id)
    } catch {
      // 忽略拒绝失败，仅从本地流程中移除该候选。
    }
    dispatch({ type: 'stateRejected', projectId, candidateId: pending.id })
  }

  const regenerate = async () => {
    if (!activeChapterId || busy) return
    setRegenerating(true)
    setError(null)
    try {
      const candidate = await apiClient.generateStateCandidate(activeChapterId)
      dispatch({ type: 'stateCandidateCreated', projectId, candidate })
    } catch (caught) {
      setError(messageFromError(caught))
    } finally {
      setRegenerating(false)
    }
  }

  return <div className="modal-backdrop" onMouseDown={event => event.target === event.currentTarget && onClose()}>
    <div className="new-book-dialog blueprint-dialog">
      <div className="dialog-heading">
        <div>
          <p className="eyebrow">STATE · 叙事状态</p>
          <h2>{pending ? '状态候选预览' : '叙事状态一览'}</h2>
        </div>
        <button className="icon-button" onClick={onClose}><X size={18} /></button>
      </div>
      {error && <div className="dialog-error"><AlertCircle size={14} />{error}</div>}
      {appliedState ? (
        <>
          {appliedState.stale && <div className="blueprint-note state-stale-note"><AlertCircle size={14} /><span>正文已修改，此状态已过期，不会被当作最新状态参与后续生成。可为当前章节重新生成状态候选。</span></div>}
          <StateSummary appliedState={appliedState} sourceChapterNumber={sourceChapterNumber} />
        </>
      ) : <div className="blueprint-note"><AlertCircle size={14} /><span>本书还没有应用过叙事状态。生成并确认一个候选后，状态才会沉淀为后续章节的生成上下文。</span></div>}
      {pending ? (
        <>
          <PendingDiff appliedState={appliedState} pending={pending} />
          <footer>
            <button className="secondary-button" disabled={busy} onClick={() => void rejectCandidate()}>放弃候选</button>
            <button className="primary-button" disabled={busy} onClick={() => void applyCandidate()}>{applying ? <LoaderCircle className="spin" size={15} /> : <GitCommitHorizontal size={15} />}{applying ? '正在应用…' : '应用状态'}</button>
          </footer>
        </>
      ) : (
        <>
          <div className="blueprint-note"><AlertCircle size={14} /><span>当前没有待确认的状态候选。状态来自已采纳章节正文的规则式提取，确认后才会作为上下文参与后续生成。</span></div>
          <footer>
            <button className="secondary-button" onClick={onClose}>关闭</button>
            <button className="primary-button" disabled={busy} onClick={() => void regenerate()}>{regenerating ? <LoaderCircle className="spin" size={16} /> : <RefreshCw size={16} />}{regenerating ? '正在生成…' : '为当前章节重新生成'}</button>
          </footer>
        </>
      )}
    </div>
  </div>
}


export default StateDialog