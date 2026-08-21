import { useCallback, useEffect, useReducer, useState } from 'react'
import {
  AlertCircle, ArrowLeft, BookOpen, Bot, ChevronDown, CircleCheck, CircleGauge,
  FileText, Focus, GitCommitHorizontal, Library, LoaderCircle, Menu, Network,
  PenLine, Play, Plus, RefreshCw, Search, Sparkles, Users, Volume2, VolumeX,
  WandSparkles, X,
} from 'lucide-react'

import { ApiError, apiClient } from './api/client'
import type {
  AppliedState, Blueprint, Candidate, Chapter, Project, ProjectCreate, StateCandidate,
} from './api/types'
import {
  createNextChapterFlow,
  initialWorkspaceState,
  switchChapterFlow,
  workspaceReducer,
} from './workspaceState'
import BlueprintDialog from './BlueprintDialog'
import StateDialog from './StateDialog'
import { messageFromError } from './errors'
import './App.css'


type View = 'library' | 'workspace'
type Theme = 'ink' | 'mountain' | 'indigo' | 'night'
type CommitMode = 'manual' | 'rules' | 'auto'


const themes: Array<{ id: Theme; name: string; colors: string[] }> = [
  { id: 'ink', name: '砚墨 · 宣纸', colors: ['#171916', '#eee8da'] },
  { id: 'mountain', name: '暮山紫 · 云雾灰', colors: ['#2a2531', '#dcd8df'] },
  { id: 'indigo', name: '青黛 · 月白', colors: ['#173638', '#edf0e9'] },
  { id: 'night', name: '夜稿 · 银砂', colors: ['#111315', '#bec2bd'] },
]


function App() {
  const [view, setView] = useState<View>('library')
  const [theme, setTheme] = useState<Theme>('ink')
  const [immersive, setImmersive] = useState(false)
  const [sound, setSound] = useState(true)
  const [leftOpen, setLeftOpen] = useState(true)
  const [rightOpen, setRightOpen] = useState(true)
  const [commitMode, setCommitMode] = useState<CommitMode>('rules')
  const [newBookOpen, setNewBookOpen] = useState(false)
  const [blueprintOpen, setBlueprintOpen] = useState(false)
  const [stateOpen, setStateOpen] = useState(false)
  const [creating, setCreating] = useState(false)
  const [state, dispatch] = useReducer(workspaceReducer, initialWorkspaceState)
  const chapter = state.activeProject?.chapters.find(
    item => item.id === state.activeChapterId,
  ) ?? state.activeProject?.chapters[0] ?? null
  const pendingStateCandidate = state.stateCandidates.find(
    candidate => candidate.chapter_id === chapter?.id && candidate.status === 'pending',
  ) ?? null

  const loadProjects = useCallback(async () => {
    dispatch({ type: 'loadStarted' })
    try {
      dispatch({ type: 'projectsLoaded', projects: await apiClient.listProjects() })
    } catch (error) {
      dispatch({ type: 'failed', message: messageFromError(error) })
    }
  }, [])

  useEffect(() => { void loadProjects() }, [loadProjects])

  const playTile = useCallback(() => {
    if (!sound) return
    const AudioContextCtor = window.AudioContext || window.webkitAudioContext
    if (!AudioContextCtor) return
    const context = new AudioContextCtor()
    const oscillator = context.createOscillator()
    const gain = context.createGain()
    oscillator.type = 'sine'
    oscillator.frequency.setValueAtTime(720 + Math.random() * 48, context.currentTime)
    oscillator.frequency.exponentialRampToValueAtTime(390, context.currentTime + 0.06)
    gain.gain.setValueAtTime(0.035, context.currentTime)
    gain.gain.exponentialRampToValueAtTime(0.001, context.currentTime + 0.075)
    oscillator.connect(gain).connect(context.destination)
    oscillator.start()
    oscillator.stop(context.currentTime + 0.08)
    oscillator.onended = () => void context.close()
  }, [sound])

  const openProject = async (projectId: string) => {
    dispatch({ type: 'loadStarted' })
    try {
      const project = await apiClient.getProject(projectId)
      const [stateSnapshot, blueprint, appliedState, stateCandidates] = await Promise.all([
        apiClient.getProjectState(projectId).catch(error => {
          if (!(error instanceof ApiError) || error.status !== 404) throw error
          return null
        }),
        // A missing (404) or otherwise failed blueprint read is not fatal:
        // it just means the project has not applied a blueprint yet.
        apiClient.getBlueprint(projectId).catch(() => null),
        // The applied narrative state and its candidates are project-level; a
        // project without either is a normal, non-fatal state.
        apiClient.getAppliedState(projectId).catch(() => null),
        apiClient.listStateCandidates(projectId).catch(() => []),
      ])
      dispatch({ type: 'projectSelected', project, stateSnapshot })
      dispatch({ type: 'blueprintLoaded', projectId, blueprint })
      dispatch({ type: 'appliedStateLoaded', projectId, appliedState })
      dispatch({ type: 'stateCandidatesLoaded', projectId, candidates: stateCandidates })
      setBlueprintOpen(false)
      setStateOpen(false)
      setView('workspace')
    } catch (error) {
      dispatch({ type: 'failed', message: messageFromError(error) })
    }
  }

  const createProject = async (input: ProjectCreate) => {
    setCreating(true)
    dispatch({ type: 'errorCleared' })
    try {
      const project = await apiClient.createProject(input)
      dispatch({ type: 'projectCreated', project })
      setNewBookOpen(false)
      setView('workspace')
    } catch (error) {
      dispatch({ type: 'failed', message: messageFromError(error) })
    } finally {
      setCreating(false)
    }
  }

  const saveDraft = useCallback(async (): Promise<Chapter | null> => {
    const currentChapter = state.activeProject?.chapters.find(
      item => item.id === state.activeChapterId,
    )
    if (!currentChapter || !state.dirty) return currentChapter ?? null
    const savedText = state.draftText
    dispatch({ type: 'saveStarted' })
    try {
      const saved = await apiClient.updateChapter(currentChapter.id, {
        title: currentChapter.title,
        canon_text: savedText,
        expected_revision: currentChapter.revision,
      })
      dispatch({ type: 'chapterSaved', chapter: saved, savedText })
      return saved
    } catch (error) {
      dispatch({ type: 'failed', message: messageFromError(error) })
      return null
    }
  }, [state.activeProject, state.activeChapterId, state.dirty, state.draftText])

  useEffect(() => {
    if (!state.dirty || !chapter) return
    const timer = window.setTimeout(() => { void saveDraft() }, 850)
    return () => window.clearTimeout(timer)
  }, [chapter, saveDraft, state.dirty, state.draftText])

  const generateCandidate = async () => {
    let currentChapter = chapter
    if (!currentChapter) return
    if (state.dirty) currentChapter = await saveDraft()
    if (!currentChapter) return
    dispatch({ type: 'candidateGenerationStarted' })
    try {
      const candidate = await apiClient.generateCandidate(
        currentChapter.id,
        '推进未知威胁，并保持当前视角与克制悬疑语气',
      )
      dispatch({ type: 'candidateGenerated', candidate })
      playTile()
    } catch (error) {
      dispatch({ type: 'failed', message: messageFromError(error) })
    }
  }

  const acceptCandidate = async () => {
    if (!state.pendingCandidate || state.dirty) return
    dispatch({ type: 'candidateAcceptanceStarted' })
    try {
      const result = await apiClient.acceptCandidate(state.pendingCandidate.id)
      dispatch({ type: 'candidateAccepted', result })
      playTile()
    } catch (error) {
      dispatch({ type: 'failed', message: messageFromError(error) })
    }
  }

  const switchChapter = useCallback(async (chapterId: string) => {
    // Flush any unsaved edits to the current chapter before leaving it. The
    // flow aborts on a failed save, so chapter A's in-flight draft is never
    // lost and never gets painted onto chapter B.
    await switchChapterFlow(chapterId, state.dirty, saveDraft, dispatch)
  }, [state.dirty, saveDraft])

  const createNextChapter = useCallback(async () => {
    const projectId = state.activeProject?.id
    if (!projectId) return
    dispatch({ type: 'errorCleared' })
    try {
      const created = await createNextChapterFlow(
        projectId,
        state.dirty,
        saveDraft,
        apiClient.createChapter,
        dispatch,
      )
      if (created) playTile()
    } catch (error) {
      dispatch({ type: 'failed', message: messageFromError(error) })
    }
  }, [state.activeProject, state.dirty, saveDraft, playTile])

  const changeDraft = (text: string) => {
    if (state.pendingCandidate) dispatch({ type: 'candidateCleared' })
    dispatch({ type: 'draftChanged', text })
  }

  return <main className={`app theme-${theme} ${immersive ? 'is-immersive' : ''}`}>
    {view === 'library' ? (
      <LibraryView
        projects={state.projects}
        loading={state.loading}
        error={state.error}
        onRetry={loadProjects}
        onOpen={openProject}
        onNew={() => setNewBookOpen(true)}
        theme={theme}
        setTheme={setTheme}
      />
    ) : state.activeProject && chapter ? (
      <Workspace
        project={state.activeProject}
        chapter={chapter}
        draftText={state.draftText}
        onDraftChange={changeDraft}
        theme={theme}
        setTheme={setTheme}
        immersive={immersive}
        setImmersive={setImmersive}
        sound={sound}
        setSound={setSound}
        leftOpen={leftOpen}
        setLeftOpen={setLeftOpen}
        rightOpen={rightOpen}
        setRightOpen={setRightOpen}
        commitMode={commitMode}
        setCommitMode={setCommitMode}
        saving={state.saving}
        dirty={state.dirty}
        generating={state.generating}
        accepting={state.accepting}
        pendingCandidate={state.pendingCandidate}
        pendingStateCandidate={pendingStateCandidate}
        appliedState={state.appliedState}
        lastState={state.lastStateSnapshot}
        error={state.error}
        onGenerate={generateCandidate}
        onAccept={acceptCandidate}
        onDiscard={() => dispatch({ type: 'candidateCleared' })}
        onOpenBlueprint={() => setBlueprintOpen(true)}
        onOpenState={() => setStateOpen(true)}
        appliedBlueprint={state.appliedBlueprint}
        onSwitchChapter={(chapterId) => void switchChapter(chapterId)}
        onCreateChapter={() => void createNextChapter()}
        onBack={() => { setView('library'); setBlueprintOpen(false); setStateOpen(false) }}
      />
    ) : null}
    {newBookOpen && (
      <NewBookDialog
        creating={creating}
        error={state.error}
        onClose={() => setNewBookOpen(false)}
        onCreate={createProject}
      />
    )}
    {view === 'workspace' && blueprintOpen && state.activeProject && (
      <BlueprintDialog
        projectId={state.activeProject.id}
        pendingBlueprint={state.pendingBlueprint}
        dispatch={dispatch}
        onClose={() => setBlueprintOpen(false)}
      />
    )}
    {view === 'workspace' && stateOpen && state.activeProject && (
      <StateDialog
        projectId={state.activeProject.id}
        project={state.activeProject}
        activeChapterId={state.activeChapterId}
        candidates={state.stateCandidates}
        appliedState={state.appliedState}
        dispatch={dispatch}
        onClose={() => setStateOpen(false)}
      />
    )}
  </main>
}


function Brand() {
  return <div className="brand"><span className="brand-seal">叙</span><span><b>墨境</b><small>NARRATIVE WORKBENCH</small></span></div>
}


function ThemeMenu({ theme, setTheme }: { theme: Theme; setTheme: (theme: Theme) => void }) {
  const [open, setOpen] = useState(false)
  const selected = themes.find(item => item.id === theme)!
  return <div className="theme-menu">
    <button className="ghost-button" onClick={() => setOpen(!open)} aria-expanded={open}>
      <span className="theme-dots">{selected.colors.map(color => <i key={color} style={{ background: color }} />)}</span>
      {selected.name}<ChevronDown size={14} />
    </button>
    {open && <div className="theme-popover">{themes.map(item => (
      <button key={item.id} className={item.id === theme ? 'active' : ''} onClick={() => { setTheme(item.id); setOpen(false) }}>
        <span>{item.colors.map(color => <i key={color} style={{ background: color }} />)}</span>
        {item.name}{item.id === theme && <CircleCheck size={15} />}
      </button>
    ))}</div>}
  </div>
}


type LibraryProps = {
  projects: Project[]
  loading: boolean
  error: string | null
  onRetry: () => void
  onOpen: (projectId: string) => void
  onNew: () => void
  theme: Theme
  setTheme: (theme: Theme) => void
}


function LibraryView(props: LibraryProps) {
  const [query, setQuery] = useState('')
  const visibleProjects = props.projects.filter(project =>
    `${project.title}${project.genre}${project.premise}`.toLowerCase().includes(query.toLowerCase()),
  )
  const totalWords = props.projects.reduce((total, project) =>
    total + project.chapters.reduce((sum, chapter) => sum + chapter.canon_text.replace(/\s/g, '').length, 0), 0)
  return <section className="library-view">
    <header className="library-header"><Brand /><div className="header-actions"><div className="search-field"><Search size={15} /><input value={query} onChange={event => setQuery(event.target.value)} aria-label="搜索作品" placeholder="搜索作品、类型或想法" /></div><ThemeMenu theme={props.theme} setTheme={props.setTheme} /><button className="avatar">砚</button></div></header>
    <div className="library-content">
      {props.error && <div className="runtime-banner"><AlertCircle size={16} /><span>{props.error}</span><button onClick={props.onRetry}><RefreshCw size={14} />重试连接</button></div>}
      <div className="library-intro"><div><p className="eyebrow">PROJECT LIBRARY · SQLITE</p><h1>你的故事，正在这里生长。</h1><p>作品、章节与正文现在保存在本地数据库中，刷新与重启都不会丢失。</p></div><button className="primary-button" onClick={props.onNew}><Plus size={17} />新建小说</button></div>
      <div className="library-section-heading"><div><h2>继续创作</h2><span>{props.projects.length} 部作品</span></div><button onClick={props.onRetry}>{props.loading ? '正在同步…' : '刷新本地库'}</button></div>
      {props.loading && props.projects.length === 0 ? <div className="empty-library"><LoaderCircle className="spin" size={24} /><b>正在读取本地作品库</b></div> : visibleProjects.length > 0 ? (
        <div className="project-grid">{visibleProjects.map((project, index) => {
          const activeChapter = project.chapters[0]
          const words = project.chapters.reduce((sum, item) => sum + item.canon_text.replace(/\s/g, '').length, 0)
          const colors = ['ember', 'jade', 'violet']
          return <article className="project-card" key={project.id} onClick={() => props.onOpen(project.id)} tabIndex={0} onKeyDown={event => event.key === 'Enter' && props.onOpen(project.id)}>
            <div className={`book-cover cover-${colors[index % colors.length]}`}><span>本地长篇</span><strong>{project.title.slice(0, 2)}<br />{project.title.slice(2)}</strong><i /></div>
            <div className="project-meta"><div className="project-title"><div><small>{project.genre || '待定类型'}</small><h3>{project.title}</h3></div><button aria-label="更多选项">•••</button></div><p>第 {activeChapter?.number ?? 1} 章 · {activeChapter?.title ?? '未命名章节'}</p><div className="progress"><i style={{ width: `${Math.min(100, 8 + (activeChapter?.revision ?? 0) * 9)}%` }} /></div><footer><span>{words.toLocaleString()} 字</span><span>revision {activeChapter?.revision ?? 0}</span></footer></div>
          </article>
        })}</div>
      ) : <div className="empty-library"><BookOpen size={25} /><b>{query ? '没有匹配的作品' : '本地作品库还是空的'}</b><small>{query ? '换一个关键词试试。' : '创建第一部小说，项目和首章会立即写入 SQLite。'}</small>{!query && <button className="secondary-button" onClick={props.onNew}><Plus size={15} />创建第一部小说</button>}</div>}
      <div className="library-bottom"><div><Sparkles size={18} /><span><b>本地创作记录</b><small>{totalWords.toLocaleString()} 字 · {props.projects.length} 个项目</small></span></div><blockquote>“AI 提供候选，作者决定什么成为正文。”</blockquote></div>
    </div>
  </section>
}


type WorkspaceProps = {
  project: Project
  chapter: Chapter
  draftText: string
  onDraftChange: (text: string) => void
  theme: Theme
  setTheme: (theme: Theme) => void
  immersive: boolean
  setImmersive: (value: boolean) => void
  sound: boolean
  setSound: (value: boolean) => void
  leftOpen: boolean
  setLeftOpen: (value: boolean) => void
  rightOpen: boolean
  setRightOpen: (value: boolean) => void
  commitMode: CommitMode
  setCommitMode: (value: CommitMode) => void
  saving: boolean
  dirty: boolean
  generating: boolean
  accepting: boolean
  pendingCandidate: Candidate | null
  pendingStateCandidate: StateCandidate | null
  appliedState: AppliedState | null
  appliedBlueprint: Blueprint | null
  lastState: { chapter_revision: number; state: { word_count: number; introduced_facts: string[] } } | null
  error: string | null
  onGenerate: () => void
  onAccept: () => void
  onDiscard: () => void
  onOpenBlueprint: () => void
  onOpenState: () => void
  onSwitchChapter: (chapterId: string) => void
  onCreateChapter: () => void
  onBack: () => void
}


function Workspace(props: WorkspaceProps) {
  const candidateAddition = props.pendingCandidate?.content.slice(props.chapter.canon_text.length) ?? ''
  const saveLabel = props.saving ? '保存中…' : props.dirty ? '等待保存' : `已保存 · r${props.chapter.revision}`
  return <section className="workspace">
    <header className="workspace-header"><div className="workspace-title"><button className="icon-button" onClick={props.onBack} aria-label="返回作品库"><ArrowLeft size={17} /></button><Brand /><span className="divider" /><div><b>{props.project.title}</b><small>第 {props.chapter.number} 章 · {props.chapter.title}</small></div></div><div className="workspace-tools"><span className={`save-state ${props.dirty ? 'dirty' : ''}`}><i />{saveLabel}</span><ThemeMenu theme={props.theme} setTheme={props.setTheme} /><button className={`ghost-button ${props.sound ? 'active' : ''}`} onClick={() => props.setSound(!props.sound)}>{props.sound ? <Volume2 size={15} /> : <VolumeX size={15} />}玉牌轻碰</button><button className={`focus-button ${props.immersive ? 'active' : ''}`} onClick={() => props.setImmersive(!props.immersive)}><Focus size={16} />{props.immersive ? '退出沉浸' : '沉浸模式'}</button></div></header>
    <div className={`workspace-body ${props.leftOpen ? '' : 'left-closed'} ${props.rightOpen ? '' : 'right-closed'}`}>
      <aside className="left-sidebar"><div className="sidebar-top"><button className="icon-button" onClick={() => props.setLeftOpen(false)}><Menu size={17} /></button><button className="add-chapter" onClick={props.onCreateChapter}><Plus size={15} />新章节</button></div><nav><p>创作</p><button className="active"><PenLine size={16} />正文写作<span>{props.chapter.number}</span></button><button onClick={props.onOpenBlueprint}><BookOpen size={16} />卷章大纲</button><p>故事</p><button><Users size={16} />人物档案</button><button><Network size={16} />关系场</button><button onClick={props.onOpenState}><CircleGauge size={16} />叙事状态{(props.pendingStateCandidate || props.appliedState?.stale) && <i className="nav-warn-dot" />}</button><button><Library size={16} />世界设定</button><p>智能</p><button><WandSparkles size={16} />AI 导演<i /></button><button><FileText size={16} />Prompt 资产</button></nav><div className="chapter-list"><div><span>章节</span><ChevronDown size={14} /></div>{props.project.chapters.map(item => <button className={item.id === props.chapter.id ? 'active' : ''} key={item.id} onClick={() => props.onSwitchChapter(item.id)}><span>{item.number} {item.title}</span>{item.id === props.chapter.id && <CircleCheck size={13} />}</button>)}</div></aside>
      {!props.leftOpen && <button className="rail-toggle left" onClick={() => props.setLeftOpen(true)} aria-label="展开左栏"><Menu size={16} /></button>}
      <article className="manuscript-area"><div className="paper"><div className="chapter-kicker">{props.project.genre || '未定类型'} · CANON</div><input className="chapter-title" value={`第${props.chapter.number}章　${props.chapter.title}`} readOnly aria-label="章节标题" /><div className="chapter-rule"><span /><i>{props.chapter.number}</i><span /></div><textarea value={props.draftText} onChange={event => props.onDraftChange(event.target.value)} spellCheck={false} aria-label="正文编辑器" placeholder="从这里写下第一句话……" /><div className="paper-footer"><span>{props.draftText.replace(/\s/g, '').length} 字</span><span>SQLite revision {props.chapter.revision}</span></div></div>{props.generating && <div className="stream-indicator"><span className="stream-orb" /><div><b>AI 正在生成候选</b><small>Canon 保持不变 · 正在读取当前章节上下文</small></div></div>}</article>
      {!props.rightOpen && <button className="rail-toggle right" onClick={() => props.setRightOpen(true)} aria-label="展开右栏"><Bot size={16} /></button>}
      <aside className="right-sidebar"><div className="inspector-title"><div><span className="agent-mark"><Bot size={16} /></span><span><b>AI 创作副驾</b><small>{props.generating ? '正在生成候选…' : props.pendingCandidate ? '候选等待审阅' : '本地模型已就绪'}</small></span></div><button className="icon-button" onClick={() => props.setRightOpen(false)}><X size={16} /></button></div>
        {props.error && <div className="inspector-error"><AlertCircle size={14} />{props.error}</div>}
        <div className="context-card"><div><span>CONTEXT PACK</span><small>revision {props.chapter.revision}</small></div><div className="context-tags"><i>{props.project.genre || '类型待定'}</i><i>第 {props.chapter.number} 章</i><i>{props.draftText.replace(/\s/g, '').length} 字 Canon</i><i>本地 SQLite</i>{props.appliedBlueprint && <i className="blueprint-badge">蓝图 v{props.appliedBlueprint.revision}</i>}{props.appliedState && (props.appliedState.stale ? <i className="state-badge-stale">状态已过期</i> : <i className="blueprint-badge">状态 v{props.appliedState.version}</i>)}</div></div>
        {props.pendingCandidate ? <div className="candidate-review"><div className="candidate-heading"><span>CANDIDATE</span><small>基于 r{props.pendingCandidate.source_revision}</small></div><p>{candidateAddition.trim() || props.pendingCandidate.content}</p><div className="candidate-note">这段内容尚未进入正文。采纳会生成 Commit、回滚文本和 Narrative State。</div><div className="candidate-actions"><button className="secondary-button" onClick={props.onDiscard}>放弃候选</button><button className="primary-button" disabled={props.accepting || props.dirty} onClick={props.onAccept}>{props.accepting ? <LoaderCircle className="spin" size={15} /> : <GitCommitHorizontal size={15} />}{props.dirty ? '等待正文保存' : '采纳为正文'}</button></div></div> : <><div className="agent-section"><p>下一步建议</p><div className="suggestion"><span>01</span><div><b>推进未知威胁</b><small>让声音来源靠近，但暂不揭示实体。</small></div></div><div className="suggestion"><span>02</span><div><b>保持当前视角</b><small>候选继承现有正文与章节 revision。</small></div></div></div><div className="agent-section"><p>导演授权</p><div className="segmented">{([['manual','逐次审批'],['rules','规则审批'],['auto','全自动']] as const).map(([id, label]) => <button key={id} className={props.commitMode === id ? 'active' : ''} onClick={() => props.setCommitMode(id)}>{label}</button>)}</div><small className="mode-help">当前纵切强制保留“候选 → 采纳”边界；自动审批将在规则引擎接入后生效。</small></div></>}
        <div className="agent-run"><button className="primary-button" disabled={props.generating || Boolean(props.pendingCandidate)} onClick={props.onGenerate}>{props.generating ? <><LoaderCircle className="spin" size={16} />生成中</> : <><Play size={16} />生成续写候选</>}</button><div className="model-badge"><i />deterministic-local · 可替换适配器</div></div>
      </aside>
    </div>
    <footer className="state-diff"><div><GitCommitHorizontal size={16} /><span><b>State Diff</b><small>{props.pendingCandidate ? '候选尚未进入 Canon' : props.lastState ? `revision ${props.lastState.chapter_revision} 已提交` : '等待第一次 Commit'}</small></span></div><div className="diff-items">{props.pendingCandidate ? <span><i className="plus">+</i>{candidateAddition.replace(/\s/g, '').length} 字待审内容</span> : props.lastState ? <><span><i className="plus">+</i>{props.lastState.state.word_count} 字 Canon</span><span><i>~</i>{props.lastState.state.introduced_facts[0] || '状态已更新'}</span></> : <span>暂无状态变更</span>}</div>{props.pendingCandidate && <button disabled={props.accepting || props.dirty} onClick={props.onAccept}>审阅并 Commit</button>}</footer>
  </section>
}


function NewBookDialog({ creating, error, onClose, onCreate }: { creating: boolean; error: string | null; onClose: () => void; onCreate: (input: ProjectCreate) => Promise<void> }) {
  const [title, setTitle] = useState('烬海回声')
  const [premise, setPremise] = useState('一艘失踪三年的科考船，突然开始向港口发送只属于一名调查员的私人记忆。')
  const [genre, setGenre] = useState('近未来悬疑')
  const submit = () => { if (title.trim()) void onCreate({ title: title.trim(), premise: premise.trim(), genre }) }
  return <div className="modal-backdrop" onMouseDown={event => event.target === event.currentTarget && onClose()}><div className="new-book-dialog"><div className="dialog-heading"><div><p className="eyebrow">NEW STORY · LOCAL FIRST</p><h2>这一次，想写一个怎样的故事？</h2></div><button className="icon-button" onClick={onClose}><X size={18} /></button></div><div className="creation-paths"><button className="active"><Sparkles size={20} /><b>从一个想法开始</b><small>立即创建 SQLite 项目与首章</small></button><button disabled><FileText size={20} /><b>导入已有大纲</b><small>下一纵切开放</small></button><button disabled><Bot size={20} /><b>交给 AI 导演</b><small>规则引擎接入后开放</small></button></div><label>书名<input className="dialog-input" value={title} maxLength={120} onChange={event => setTitle(event.target.value)} /></label><label>一句话想法<textarea value={premise} onChange={event => setPremise(event.target.value)} /></label><div className="quick-fields"><label>主要类型<select value={genre} onChange={event => setGenre(event.target.value)}><option>近未来悬疑</option><option>古风群像</option><option>奇幻冒险</option><option>现实情感</option></select></label><label>存储方式<select disabled value="SQLite"><option>SQLite</option></select></label><label>模型适配器<select disabled value="本地确定性"><option>本地确定性</option></select></label></div>{error && <div className="dialog-error"><AlertCircle size={14} />{error}</div>}<footer><button className="secondary-button" onClick={onClose}>稍后再说</button><button className="primary-button" disabled={creating || !title.trim()} onClick={submit}>{creating ? <LoaderCircle className="spin" size={16} /> : <Plus size={16} />}{creating ? '正在创建…' : '创建本地项目'}</button></footer></div></div>
}


declare global { interface Window { webkitAudioContext?: typeof AudioContext } }

export default App
