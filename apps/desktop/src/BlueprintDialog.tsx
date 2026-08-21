import { useState } from 'react'
import {
  AlertCircle, GitCommitHorizontal, LoaderCircle, Sparkles, X,
} from 'lucide-react'

import { ApiError, apiClient } from './api/client'
import type { BlueprintCandidate, BlueprintSourceFormat } from './api/types'
import type { WorkspaceAction } from './workspaceState'
import { messageFromError } from './errors'


type BlueprintDialogProps = {
  projectId: string
  pendingBlueprint: BlueprintCandidate | null
  dispatch: (action: WorkspaceAction) => void
  onClose: () => void
}


function blueprintErrorFrom(error: unknown): string {
  if (error instanceof ApiError && error.status === 422) {
    const detail = error.detail
    if (detail && typeof detail === 'object' && 'code' in detail) {
      const code = (detail as { code?: unknown }).code
      if (code === 'invalid_blueprint') {
        return '未能从这份大纲中解析出蓝图（缺少前提、人物或章节计划），请检查格式后重试。'
      }
    }
  }
  return messageFromError(error)
}


function BlueprintDialog({ projectId, pendingBlueprint, dispatch, onClose }: BlueprintDialogProps) {
  const [sourceText, setSourceText] = useState('')
  const [sourceFormat, setSourceFormat] = useState<BlueprintSourceFormat>('markdown')
  const [generating, setGenerating] = useState(false)
  const [applying, setApplying] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [candidate, setCandidate] = useState<BlueprintCandidate | null>(
    pendingBlueprint?.project_id === projectId ? pendingBlueprint : null,
  )

  const generate = async () => {
    const text = sourceText.trim()
    if (!text || generating || applying) return
    dispatch({ type: 'blueprintGenerationStarted' })
    setGenerating(true)
    setError(null)
    try {
      const generated = await apiClient.generateBlueprintCandidate(projectId, text, sourceFormat)
      setCandidate(generated)
      dispatch({ type: 'blueprintGenerated', candidate: generated })
    } catch (caught) {
      setError(blueprintErrorFrom(caught))
    } finally {
      setGenerating(false)
    }
  }

  const applyCandidate = async () => {
    if (!candidate || applying || generating) return
    dispatch({ type: 'blueprintApplyStarted' })
    setApplying(true)
    setError(null)
    try {
      const result = await apiClient.acceptBlueprintCandidate(candidate.id)
      dispatch({ type: 'blueprintApplied', projectId, result })
      onClose()
    } catch (caught) {
      setError(blueprintErrorFrom(caught))
      setApplying(false)
    }
  }

  const discardCandidate = async () => {
    if (!candidate || applying || generating) return
    // The backend rejection is best-effort: even when it fails the local
    // candidate is dropped and the dialog closes.
    try {
      await apiClient.rejectBlueprintCandidate(candidate.id)
    } catch {
      // 忽略拒绝失败，仅从本地蓝图流程中移除候选。
    }
    dispatch({ type: 'blueprintDiscarded' })
    onClose()
  }

  return <div className="modal-backdrop" onMouseDown={event => event.target === event.currentTarget && onClose()}>
    <div className="new-book-dialog blueprint-dialog">
      <div className="dialog-heading">
        <div>
          <p className="eyebrow">BLUEPRINT · 书级蓝图</p>
          <h2>{candidate ? '蓝图候选预览' : '从大纲生成书级蓝图'}</h2>
        </div>
        <button className="icon-button" onClick={onClose}><X size={18} /></button>
      </div>
      {error && <div className="dialog-error"><AlertCircle size={14} />{error}</div>}
      {candidate ? (
        <>
          <div className="blueprint-note"><AlertCircle size={14} /><span>这仍是蓝图候选，尚未进入正式蓝图。确认无误后点击「应用为蓝图」，它才会成为本书的正式蓝图。</span></div>
          <div className="blueprint-preview">
            <section className="blueprint-section"><h3>故事前提 PREMISE</h3><p className="blueprint-premise">{candidate.premise}</p></section>
            <section className="blueprint-section"><h3>人物 CHARACTERS</h3><ul className="blueprint-characters">{candidate.characters.map((character, index) => <li key={index}><b>{character.name}</b><span>{character.role}</span><small>{character.summary}</small></li>)}</ul></section>
            <section className="blueprint-section"><h3>世界规则 WORLD RULES</h3><div className="context-tags">{candidate.world_rules.map((rule, index) => <i key={index}>{rule}</i>)}</div></section>
            <section className="blueprint-section"><h3>章节计划 CHAPTER PLANS</h3><ol className="blueprint-plans">{candidate.chapter_plans.map(plan => <li key={plan.number}><b>第 {plan.number} 章 · {plan.title}</b></li>)}</ol></section>
          </div>
          <footer><button className="secondary-button" disabled={applying || generating} onClick={() => void discardCandidate()}>放弃</button><button className="primary-button" disabled={applying || generating} onClick={() => void applyCandidate()}>{applying ? <LoaderCircle className="spin" size={15} /> : <GitCommitHorizontal size={15} />}{applying ? '正在应用…' : '应用为蓝图'}</button></footer>
        </>
      ) : (
        <>
          <label>大纲文本<textarea className="blueprint-textarea" value={sourceText} onChange={event => setSourceText(event.target.value)} placeholder={'粘贴整本书的大纲：故事前提、人物、世界规则与章节计划……'} spellCheck={false} /></label>
          <div className="blueprint-format-row">
            <label>大纲格式<select value={sourceFormat} onChange={event => setSourceFormat(event.target.value as BlueprintSourceFormat)}><option value="markdown">Markdown</option><option value="plain_text">纯文本</option></select></label>
            <small className="blueprint-format-hint">Markdown 通常能解析出更完整的结构。</small>
          </div>
          <footer><button className="secondary-button" onClick={onClose}>取消</button><button className="primary-button" disabled={generating || applying || !sourceText.trim()} onClick={() => void generate()}>{generating ? <LoaderCircle className="spin" size={16} /> : <Sparkles size={16} />}{generating ? '正在生成…' : '生成蓝图候选'}</button></footer>
        </>
      )}
    </div>
  </div>
}


export default BlueprintDialog