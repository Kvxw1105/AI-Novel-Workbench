import { useCallback, useEffect, useReducer, useRef, useState } from 'react'
import {
  AlertCircle, ArrowLeft, BookOpen, Bot, ChevronDown, CircleCheck, CircleGauge,
  FileText, Focus, GitCommitHorizontal, Library, LoaderCircle, Menu, Network,
  PenLine, Play, Plus, RefreshCw, Search, Sparkles, Square, Users, Volume2,
  VolumeX, WandSparkles, X,
} from 'lucide-react'

import { ApiError, apiClient } from './api/client'
import type {
  AppliedState, Blueprint, CandidateBatch, Chapter, DirectorRun, DirectorRunEvent, DirectorStepResult, Project, ProjectCreate, Readiness, StateCandidate,
} from './api/types'
import {
  createNextChapterFlow,
  initialWorkspaceState,
  switchChapterFlow,
  workspaceReducer,
} from './workspaceState'
import {
  isRunLive,
  isRunTerminal,
  needsRunSnapshot,
  resumeCursor,
  runPhaseLabel,
  reasonLabel,
} from './directorEvents'
import {
  DIRECTOR_THRESHOLDS,
  defaultDirectorPolicy,
  directorReasonLabel,
  directorRunRequest,
  expectedProviderCalls,
  rejectionCodeLabel,
} from './director'
import type { DirectorPolicy } from './director'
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


const metricStatusLabel: Record<'pass' | 'warn' | 'fail' | 'na', string> = {
  pass: '通过',
  warn: '警告',
  fail: '未达标',
  na: '不适用',
}


function App() {
  const [view, setView] = useState<View>('library')
  const [theme, setTheme] = useState<Theme>('ink')
  const [immersive, setImmersive] = useState(false)
  const [sound, setSound] = useState(true)
  const [leftOpen, setLeftOpen] = useState(true)
  const [rightOpen, setRightOpen] = useState(true)
  const [commitMode, setCommitMode] = useState<CommitMode>('rules')
  // User-tunable acceptance policy shown in the director area. Switching mode
  // back to its defaults keeps the visible thresholds honest per mode.
  const [directorPolicy, setDirectorPolicy] = useState<DirectorPolicy>(
    () => defaultDirectorPolicy('rules'),
  )
  const [newBookOpen, setNewBookOpen] = useState(false)
  const [blueprintOpen, setBlueprintOpen] = useState(false)
  const [stateOpen, setStateOpen] = useState(false)
  const [creating, setCreating] = useState(false)
  const [readiness, setReadiness] = useState<Readiness | null>(null)
  const [state, dispatch] = useReducer(workspaceReducer, initialWorkspaceState)
  const [batchCount, setBatchCount] = useState<2 | 3>(2)
  const [runChapterCount, setRunChapterCount] = useState<1 | 2 | 3 | 4 | 5>(3)
  // Monotonic epoch handed to the reducer so a late response of an older
  // batch generation can never overwrite a newer one.
  const batchEpochRef = useRef(0)
  // Same epoch pattern for streaming generation, plus a handle to abort the
  // in-flight SSE request (the stop button in the manuscript area).
  const streamEpochRef = useRef(0)
  const streamAbortRef = useRef<AbortController | null>(null)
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

  useEffect(() => {
    void loadProjects()
    void apiClient.readiness().then(setReadiness).catch(() => setReadiness(null))
  }, [loadProjects])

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
      const [stateSnapshot, blueprint, appliedState, stateCandidates, activeRun] = await Promise.all([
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
        // Run discovery: after a page refresh or an API restart the client
        // re-attaches to any still-live director run (running / paused /
        // advancing) instead of losing track of the auto-writing loop.
        apiClient.activeDirectorRun(projectId).catch(() => null),
      ])
      dispatch({ type: 'projectSelected', project, stateSnapshot })
      dispatch({ type: 'blueprintLoaded', projectId, blueprint })
      dispatch({ type: 'appliedStateLoaded', projectId, appliedState })
      dispatch({ type: 'stateCandidatesLoaded', projectId, candidates: stateCandidates })
      setBlueprintOpen(false)
      setStateOpen(false)
      setView('workspace')
      if (activeRun?.run) {
        void attachToRun(activeRun.run)
      }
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

  const switchCommitMode = (mode: CommitMode) => {
    setCommitMode(mode)
    if (mode !== 'manual') setDirectorPolicy(defaultDirectorPolicy(mode))
  }

  // Leaving the workspace drops the run subscription; re-entering re-attaches
  // through openProject's discovery.
  useEffect(() => {
    if (view !== 'workspace') {
      runEventsAbortRef.current?.abort()
      runEventsAbortRef.current = null
      dispatch({ type: 'directorRunCleared' })
    }
  }, [view])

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

  // --- Driver-run observation: the backend drives; we subscribe & control ---
  const runEventsAbortRef = useRef<AbortController | null>(null)
  const runCursorRef = useRef(0)

  /** Long-lived SSE subscription to a run's event ledger. Replays missed
   *  events from our cursor after any disconnect (server is cursor-based, so
   *  nothing is duplicated or lost), refreshes the run snapshot on
   *  state-carrying events, and stops only when the run is terminal or the
   *  subscription is replaced/aborted. */
  const subscribeDirectorRun = async (runId: string) => {
    runEventsAbortRef.current?.abort()
    const abort = new AbortController()
    runEventsAbortRef.current = abort
    while (!abort.signal.aborted) {
      try {
        await apiClient.directorRunEvents(
          runId,
          runCursorRef.current,
          event => {
            runCursorRef.current = Math.max(runCursorRef.current, event.sequence)
            dispatch({ type: 'directorRunEventReceived', event })
            if (needsRunSnapshot(event.event_type)) {
              void apiClient.getDirectorRun(runId).then(run => {
                dispatch({ type: 'directorRunUpdated', run })
              }).catch(() => undefined)
            }
            if (event.event_type === 'committed' || event.event_type === 'state_updated') {
              // New chapters can be created server-side; keep the project fresh.
              if (state.activeProject) {
                void apiClient.getProject(state.activeProject.id).then(project => {
                  dispatch({
                    type: 'projectRefreshed',
                    project,
                    chapterId: event.chapter_id ?? state.activeChapterId ?? '',
                  })
                }).catch(() => undefined)
              }
            }
          },
          abort.signal,
        )
        // Stream ended server-side: refresh once and stop if the run is done.
        const fresh = await apiClient.getDirectorRun(runId).catch(() => null)
        if (!fresh) break
        dispatch({ type: 'directorRunUpdated', run: fresh })
        if (isRunTerminal(fresh.status)) break
        await new Promise(resolve => window.setTimeout(resolve, 400))
      } catch (error) {
        if (error instanceof DOMException && error.name === 'AbortError') return
        // Transient failure (e.g. the API itself restarted): retry from the
        // cursor — the server replays only what we missed.
        await new Promise(resolve => window.setTimeout(resolve, 800))
      }
    }
  }

  /** Re-attach after a page refresh or API restart: re-arm crash-stranded
   *  runs (advancing) and subscribe to the ledger from the persisted cursor. */
  const attachToRun = async (run: DirectorRun) => {
    dispatch({ type: 'directorRunDiscovered', run })
    runCursorRef.current = resumeCursor(run, [])
    if (run.status === 'advancing') {
      const resumed = await apiClient.resumeDirectorRun(run.id).catch(() => null)
      if (resumed) dispatch({ type: 'directorRunUpdated', run: resumed })
    }
    void subscribeDirectorRun(run.id)
  }

  const startDirectorRun = async () => {
    if (!state.activeProject) return
    const existing = state.directorRun
    if (existing && isRunLive(existing)) return
    if (state.dirty && !await saveDraft()) return
    dispatch({ type: 'errorCleared' })
    try {
      const run = await apiClient.createDirectorRun(
        state.activeProject.id,
        directorRunRequest(
          '推进未知威胁，并保持当前视角与克制悬疑语气',
          runChapterCount,
          batchCount,
          directorPolicy,
          commitMode,
        ),
      )
      dispatch({ type: 'directorRunDiscovered', run })
      runCursorRef.current = resumeCursor(run, [])
      void subscribeDirectorRun(run.id)
      playTile()
    } catch (error) {
      dispatch({ type: 'failed', message: messageFromError(error) })
    }
  }

  const pauseDirectorRun = async () => {
    const run = state.directorRun
    if (!run || run.status !== 'running') return
    try {
      const updated = await apiClient.pauseDirectorRun(run.id)
      dispatch({ type: 'directorRunUpdated', run: updated })
    } catch (error) {
      dispatch({ type: 'failed', message: messageFromError(error) })
    }
  }

  const cancelDirectorRun = async () => {
    const run = state.directorRun
    if (!run) return
    if (run.status !== 'running' && run.status !== 'paused') return
    try {
      const updated = await apiClient.cancelDirectorRun(run.id)
      dispatch({ type: 'directorRunUpdated', run: updated })
    } catch (error) {
      dispatch({ type: 'failed', message: messageFromError(error) })
    }
  }

  const resumeDirectorRun = async () => {
    const run = state.directorRun
    if (!run || run.status !== 'paused') return
    try {
      const resumed = await apiClient.resumeDirectorRun(run.id)
      dispatch({ type: 'directorRunUpdated', run: resumed })
      runCursorRef.current = resumeCursor(resumed, state.directorRunEvents)
      void subscribeDirectorRun(resumed.id)
    } catch (error) {
      dispatch({ type: 'failed', message: messageFromError(error) })
    }
  }

  const acceptAwaitingCandidate = async () => {
    const pending = state.directorRun?.pending_approval
    if (!pending || state.dirty) return
    dispatch({ type: 'candidateAcceptanceStarted' })
    try {
      const result = await apiClient.acceptCandidate(pending.candidate_id)
      dispatch({ type: 'candidateAccepted', result })
      playTile()
    } catch (error) {
      dispatch({ type: 'failed', message: messageFromError(error) })
    }
  }

  const rejectAwaitingCandidate = async () => {
    const pending = state.directorRun?.pending_approval
    if (!pending) return
    try {
      await apiClient.rejectCandidate(pending.candidate_id)
    } catch (error) {
      // Already consumed server-side (404/409) is fine; only real failures
      // should surface.
      if (!(error instanceof ApiError && (error.status === 404 || error.status === 409))) {
        dispatch({ type: 'failed', message: messageFromError(error) })
      }
    }
  }

  const generateCandidatesBatch = async () => {
    let currentChapter = chapter
    if (!currentChapter) return
    if (state.dirty) currentChapter = await saveDraft()
    if (!currentChapter) return
    batchEpochRef.current += 1
    const epoch = batchEpochRef.current
    dispatch({ type: 'candidateBatchStarted', chapterId: currentChapter.id, epoch })
    try {
      const batch = await apiClient.generateCandidates(
        currentChapter.id,
        '推进未知威胁，并保持当前视角与克制悬疑语气',
        batchCount,
      )
      dispatch({ type: 'candidateBatchGenerated', chapterId: currentChapter.id, batch, epoch })
      playTile()
    } catch (error) {
      dispatch({ type: 'failed', message: messageFromError(error) })
    }
  }

  const generateStreaming = async () => {
    // Stream one candidate into the manuscript area. The dirty draft is
    // flushed first so the stream is based on the revision the author sees;
    // the live text is only a preview — Canon changes only if the finished
    // candidate is accepted.
    let currentChapter = chapter
    if (!currentChapter) return
    if (state.dirty) currentChapter = await saveDraft()
    if (!currentChapter) return
    streamEpochRef.current += 1
    const epoch = streamEpochRef.current
    const abort = new AbortController()
    streamAbortRef.current = abort
    dispatch({ type: 'streamStarted', chapterId: currentChapter.id, epoch })
    try {
      const candidate = await apiClient.streamCandidate(
        currentChapter.id,
        '推进未知威胁，并保持当前视角与克制悬疑语气',
        text => {
          dispatch({ type: 'streamToken', chapterId: currentChapter.id, epoch, text })
        },
        abort.signal,
      )
      dispatch({ type: 'streamFinished', chapterId: currentChapter.id, epoch, candidate })
      playTile()
    } catch (error) {
      if (error instanceof DOMException && error.name === 'AbortError') {
        // A deliberate user stop: not an error, just clear the preview.
        dispatch({ type: 'streamAborted', chapterId: currentChapter.id, epoch })
        return
      }
      dispatch({
        type: 'streamFailed',
        chapterId: currentChapter.id,
        epoch,
        message: messageFromError(error),
      })
    } finally {
      streamAbortRef.current = null
    }
  }

  const stopStreaming = () => {
    // Aborting mid-stream leaves no candidate and no Canon change server-side.
    streamAbortRef.current?.abort()
  }

  const acceptSelectedCandidate = async () => {
    const selected = state.candidateBatch?.candidates.find(
      candidate => candidate.id === state.selectedCandidateId,
    )
    if (!selected || state.dirty) return
    dispatch({ type: 'candidateAcceptanceStarted' })
    try {
      const result = await apiClient.acceptCandidate(selected.id)
      dispatch({ type: 'candidateAccepted', result })
      playTile()
    } catch (error) {
      dispatch({ type: 'failed', message: messageFromError(error) })
    }
  }

  const discardCandidate = async (candidateId: string) => {
    if (!chapter) return
    // The rejection is fired against the server; the local removal is
    // optimistic and dispatched only on success.
    try {
      await apiClient.rejectCandidate(candidateId)
    } catch (error) {
      dispatch({ type: 'failed', message: messageFromError(error) })
      // 404/409 mean the candidate is already gone or no longer pending
      // server-side, so the grid should still drop it to stay in sync.
      if (error instanceof ApiError && (error.status === 404 || error.status === 409)) {
        dispatch({ type: 'candidateDiscarded', candidateId, chapterId: chapter.id })
      }
      return
    }
    dispatch({ type: 'candidateDiscarded', candidateId, chapterId: chapter.id })
  }

  const selectCandidate = (candidateId: string) => {
    dispatch({ type: 'candidateBatchSelectionChanged', candidateId })
  }

  const switchChapter = useCallback(async (chapterId: string) => {
    // Flush any unsaved edits to the current chapter before leaving it, so
    // chapter A's in-flight work never gets painted onto chapter B. A failed
    // or stale save aborts the switch and keeps the current draft (see
    // switchChapterFlow).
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
        setCommitMode={switchCommitMode}
        directorBusy={state.directorBusy}
        directorResult={state.directorResult}
        directorPolicy={directorPolicy}
        setDirectorPolicy={setDirectorPolicy}
        directorRun={state.directorRun}
        directorRunEvents={state.directorRunEvents}
        directorRunPhase={runPhaseLabel(state.directorRun)}
        directorRunActive={Boolean(state.directorRun && isRunLive(state.directorRun))}
        onDirectorRunStart={() => void startDirectorRun()}
        onDirectorRunPause={() => void pauseDirectorRun()}
        onDirectorRunResume={() => void resumeDirectorRun()}
        onDirectorRunCancel={() => void cancelDirectorRun()}
        onAcceptAwaitingCandidate={() => void acceptAwaitingCandidate()}
        onRejectAwaitingCandidate={() => void rejectAwaitingCandidate()}
        runChapterCount={runChapterCount}
        setRunChapterCount={setRunChapterCount}
        saving={state.saving}
        dirty={state.dirty}
        generating={state.generating}
        streaming={state.streaming}
        streamText={state.streamText}
        onStreamGenerate={() => void generateStreaming()}
        onStreamStop={stopStreaming}
        accepting={state.accepting}
pendingStateCandidate={pendingStateCandidate}
        appliedState={state.appliedState}
        candidateBatch={state.candidateBatch}
        selectedCandidateId={state.selectedCandidateId}
        batchCount={batchCount}
        setBatchCount={setBatchCount}
        lastState={state.lastStateSnapshot}
        error={state.error}
        onGenerate={() => void generateCandidatesBatch()}
        onAccept={() => void acceptSelectedCandidate()}
        onDiscardCandidate={discardCandidate}
        onSelectCandidate={selectCandidate}
        onOpenBlueprint={() => setBlueprintOpen(true)}
        onOpenState={() => setStateOpen(true)}
        appliedBlueprint={state.appliedBlueprint}
        readiness={readiness}
        onSwitchChapter={(chapterId) => void switchChapter(chapterId)}
        onCreateChapter={() => void createNextChapter()}
        onBack={() => { setView('library'); setBlueprintOpen(false); setStateOpen(false) }}
      />
    ) : null}
    {newBookOpen && (
      <NewBookDialog
        creating={creating}
        error={state.error}
        providerName={readiness?.model.provider ?? '状态未知'}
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
  directorBusy: boolean
  directorResult: DirectorStepResult | null
  directorPolicy: DirectorPolicy
  setDirectorPolicy: (policy: DirectorPolicy) => void
  directorRun: DirectorRun | null
  directorRunEvents: DirectorRunEvent[]
  directorRunPhase: string
  directorRunActive: boolean
  runChapterCount: 1 | 2 | 3 | 4 | 5
  setRunChapterCount: (value: 1 | 2 | 3 | 4 | 5) => void
  onDirectorRunStart: () => void
  onDirectorRunPause: () => void
  onDirectorRunResume: () => void
  onDirectorRunCancel: () => void
  onAcceptAwaitingCandidate: () => void
  onRejectAwaitingCandidate: () => void
  saving: boolean
  dirty: boolean
  generating: boolean
  streaming: boolean
  streamText: string
  onStreamGenerate: () => void
  onStreamStop: () => void
  accepting: boolean
pendingStateCandidate: StateCandidate | null
  appliedState: AppliedState | null
  candidateBatch: CandidateBatch | null
  selectedCandidateId: string | null
  batchCount: 2 | 3
  setBatchCount: (value: 2 | 3) => void
  appliedBlueprint: Blueprint | null
  readiness: Readiness | null
  lastState: { chapter_revision: number; state: { word_count: number; introduced_facts: string[] } } | null
  error: string | null
  onGenerate: () => void
  onAccept: () => void
  onDiscardCandidate: (candidateId: string) => void
  onSelectCandidate: (candidateId: string) => void
  onOpenBlueprint: () => void
  onOpenState: () => void
  onSwitchChapter: (chapterId: string) => void
  onCreateChapter: () => void
  onBack: () => void
}


/** Live streamed draft of the current run: token events appended in order,
 *  prefixed by their candidate index. */
function runLiveDraft(run: DirectorRun | null, events: DirectorRunEvent[]): string {
  if (!run) return ''
  const relevant = events.filter(event => event.event_type === 'token')
  const texts = relevant
    .map(event => String(event.payload?.text ?? ''))
  return texts.join('')
}


/** The candidate payload of the run's pending approval (from candidate_ready
 *  events) — the reviewable content for awaiting_approval. */
function pendingApprovalCandidate(
  run: DirectorRun | null,
  events: DirectorRunEvent[],
): { candidate_id: string; content: string } | null {
  if (!run?.pending_approval) return null
  const id = run.pending_approval.candidate_id
  for (let index = events.length - 1; index >= 0; index -= 1) {
    const event = events[index]
    if (event.event_type === 'candidate_ready' && event.payload?.candidate_id === id) {
      return {
        candidate_id: id,
        content: String(event.payload?.content ?? ''),
      }
    }
  }
  return null
}


function Workspace(props: WorkspaceProps) {
  const batch = props.candidateBatch
  const selectedCandidate = batch?.candidates.find(
    candidate => candidate.id === props.selectedCandidateId,
  ) ?? null
  const selectedAddition = selectedCandidate
    ? selectedCandidate.content.slice(props.chapter.canon_text.length).trim() || selectedCandidate.content
    : ''
  const liveDraft = props.directorRunActive || props.directorRun?.status === 'awaiting_approval'
    ? runLiveDraft(props.directorRun, props.directorRunEvents)
    : ''
  const awaiting = pendingApprovalCandidate(props.directorRun, props.directorRunEvents)
  const saveLabel = props.saving ? '保存中…' : props.dirty ? '等待保存' : `已保存 · r${props.chapter.revision}`
  const providerLabel = props.readiness
    ? `${props.readiness.model.provider}${props.readiness.status === 'ready' ? ' · 已就绪' : ' · 配置未就绪'}`
    : '模型状态未知'
  return <section className="workspace">
    <header className="workspace-header"><div className="workspace-title"><button className="icon-button" onClick={props.onBack} aria-label="返回作品库"><ArrowLeft size={17} /></button><Brand /><span className="divider" /><div><b>{props.project.title}</b><small>第 {props.chapter.number} 章 · {props.chapter.title}</small></div></div><div className="workspace-tools"><span className={`save-state ${props.dirty ? 'dirty' : ''}`}><i />{saveLabel}</span><ThemeMenu theme={props.theme} setTheme={props.setTheme} /><button className={`ghost-button ${props.sound ? 'active' : ''}`} onClick={() => props.setSound(!props.sound)}>{props.sound ? <Volume2 size={15} /> : <VolumeX size={15} />}玉牌轻碰</button><button className={`focus-button ${props.immersive ? 'active' : ''}`} onClick={() => props.setImmersive(!props.immersive)}><Focus size={16} />{props.immersive ? '退出沉浸' : '沉浸模式'}</button></div></header>
    <div className={`workspace-body ${props.leftOpen ? '' : 'left-closed'} ${props.rightOpen ? '' : 'right-closed'}`}>
      <aside className="left-sidebar"><div className="sidebar-top"><button className="icon-button" onClick={() => props.setLeftOpen(false)}><Menu size={17} /></button><button className="add-chapter" onClick={props.onCreateChapter}><Plus size={15} />新章节</button></div><nav><p>创作</p><button className="active"><PenLine size={16} />正文写作<span>{props.chapter.number}</span></button><button onClick={props.onOpenBlueprint}><BookOpen size={16} />卷章大纲</button><p>故事</p><button><Users size={16} />人物档案</button><button><Network size={16} />关系场</button><button onClick={props.onOpenState}><CircleGauge size={16} />叙事状态{(props.pendingStateCandidate || props.appliedState?.stale) && <i className="nav-warn-dot" />}</button><button><Library size={16} />世界设定</button><p>智能</p><button><WandSparkles size={16} />AI 导演<i /></button><button><FileText size={16} />Prompt 资产</button></nav><div className="chapter-list"><div><span>章节</span><ChevronDown size={14} /></div>{props.project.chapters.map(item => <button className={item.id === props.chapter.id ? 'active' : ''} key={item.id} onClick={() => props.onSwitchChapter(item.id)}><span>{item.number} {item.title}</span>{item.id === props.chapter.id && <CircleCheck size={13} />}</button>)}</div></aside>
      {!props.leftOpen && <button className="rail-toggle left" onClick={() => props.setLeftOpen(true)} aria-label="展开左栏"><Menu size={16} /></button>}
      <article className="manuscript-area"><div className="paper"><div className="chapter-kicker">{props.project.genre || '未定类型'} · CANON</div><input className="chapter-title" value={`第${props.chapter.number}章　${props.chapter.title}`} readOnly aria-label="章节标题" /><div className="chapter-rule"><span /><i>{props.chapter.number}</i><span /></div><textarea value={props.draftText} onChange={event => props.onDraftChange(event.target.value)} spellCheck={false} aria-label="正文编辑器" placeholder="从这里写下第一句话……" />{props.streaming && <div className="stream-draft" aria-live="polite"><div className="stream-draft-head"><span className="stream-orb" /><b>AI 正在续写</b><small>实时预览 · 尚未写入 Canon</small><button className="stop-stream" onClick={props.onStreamStop} aria-label="停止生成"><Square size={12} />停止</button></div><p>{props.streamText}<span className="stream-caret" /></p></div>}<div className="paper-footer"><span>{props.draftText.replace(/\s/g, '').length} 字</span><span>SQLite revision {props.chapter.revision}</span></div></div>{props.generating && !props.streaming && <div className="stream-indicator"><span className="stream-orb" /><div><b>AI 正在生成候选</b><small>Canon 保持不变 · 正在读取当前章节上下文</small></div></div>}</article>
      {!props.rightOpen && <button className="rail-toggle right" onClick={() => props.setRightOpen(true)} aria-label="展开右栏"><Bot size={16} /></button>}
      <aside className="right-sidebar"><div className="inspector-title"><div><span className="agent-mark"><Bot size={16} /></span><span><b>AI 创作副驾</b><small>{props.generating ? '正在生成候选…' : props.candidateBatch ? '候选等待审阅' : providerLabel}</small></span></div><button className="icon-button" onClick={() => props.setRightOpen(false)}><X size={16} /></button></div>
        {props.error && <div className="inspector-error"><AlertCircle size={14} />{props.error}</div>}
<div className="context-card"><div><span>CONTEXT PACK</span><small>revision {props.chapter.revision}</small></div><div className="context-tags"><i>{props.project.genre || '类型待定'}</i><i>第 {props.chapter.number} 章</i><i>{props.draftText.replace(/\s/g, '').length} 字 Canon</i><i>本地 SQLite</i>{props.appliedBlueprint && <i className="blueprint-badge">蓝图 v{props.appliedBlueprint.revision}</i>}{props.appliedState && (props.appliedState.stale ? <i className="state-badge-stale">状态已过期</i> : <i className="blueprint-badge">状态 v{props.appliedState.version}</i>)}</div></div>
        {batch && batch.candidates.length > 0 ? <div className="candidate-review"><div className="candidate-heading"><span>候选</span><small>{batch.candidates.length} 个待审 · 采纳将生成叙事状态候选</small></div><div className="candidate-grid">{batch.candidates.map(candidate => {
          const selected = candidate.id === props.selectedCandidateId
          const addition = candidate.content.slice(props.chapter.canon_text.length).trim() || candidate.content
          const metrics = candidate.metrics
          return <article key={candidate.id} className={`candidate-card ${selected ? 'selected' : ''}`} aria-label={`候选 ${candidate.index_in_batch + 1}/${batch.requested_count}`}><div className="candidate-card-head"><span>候选 {candidate.index_in_batch + 1}/{batch.requested_count}</span><small>基于 r{candidate.source_revision}</small></div>{metrics ? <div className="metrics-box"><small className="metrics-disclaimer">{metrics.disclaimer}</small><div className="metrics-chips">{metrics.dimensions.map(dimension => <span key={dimension.name} className={`metric-chip ${dimension.status}`}>{dimension.name} {dimension.score}（{metricStatusLabel[dimension.status]}）</span>)}</div><div className="issues-list"><b>主要问题</b>{metrics.issues.length > 0 ? metrics.issues.map(issue => <span key={issue}>· {issue}</span>) : <span>未发现明显机械问题</span>}</div></div> : <small className="metrics-disclaimer metrics-empty">无质量评价（评价器未运行）</small>}<p className="candidate-content">{addition}</p><div className="candidate-card-actions">{selected ? <button className="select-button selected" disabled aria-label={`候选 ${candidate.index_in_batch + 1} 已选择`}>已选择</button> : <button className="select-button" onClick={() => props.onSelectCandidate(candidate.id)} aria-label={`选择候选 ${candidate.index_in_batch + 1}`}>选择</button>}<button className="discard-button" onClick={() => props.onDiscardCandidate(candidate.id)} aria-label={`放弃候选 ${candidate.index_in_batch + 1}`}>放弃</button></div></article>
        })}</div><div className="candidate-actions"><button className="primary-button" disabled={!props.selectedCandidateId || props.accepting || props.dirty} onClick={props.onAccept}>{props.accepting ? <><LoaderCircle className="spin" size={15} />采纳中</> : <><GitCommitHorizontal size={15} />{props.dirty ? '等待正文保存' : '采纳所选为正文'}</>}</button></div><div className="batch-warnings"><span>已调用 {batch.calls_made} 次 · Provider: {batch.provider_name}</span>{batch.warnings.map(warning => <small key={warning}>· {warning}</small>)}</div></div> : <><div className="agent-section"><p>下一步建议</p><div className="suggestion"><span>01</span><div><b>推进未知威胁</b><small>让声音来源靠近，但暂不揭示实体。</small></div></div><div className="suggestion"><span>02</span><div><b>保持当前视角</b><small>候选继承现有正文与章节 revision。</small></div></div></div><div className="agent-section"><p>导演授权</p><div className="segmented">{([['manual','逐次审批'],['rules','规则审批'],['auto','连续自动']] as const).map(([id, label]) => <button key={id} className={props.commitMode === id ? 'active' : ''} onClick={() => props.setCommitMode(id)}>{label}</button>)}</div>{props.commitMode !== 'manual' && <div className="director-policy"><div className="policy-row"><span>合格阈值</span><div className="threshold-selector">{DIRECTOR_THRESHOLDS.map(threshold => <button key={threshold} className={props.directorPolicy.min_overall_score === threshold ? 'active' : ''} onClick={() => props.setDirectorPolicy({ ...props.directorPolicy, min_overall_score: threshold })}>{threshold.toFixed(2)}</button>)}</div></div><div className="policy-row"><span>警告也暂停</span><button className={`policy-switch ${props.directorPolicy.reject_on_warn ? 'on' : ''}`} role="switch" aria-checked={props.directorPolicy.reject_on_warn} onClick={() => props.setDirectorPolicy({ ...props.directorPolicy, reject_on_warn: !props.directorPolicy.reject_on_warn })}><i /></button></div><small className="cost-note">预计每章真实调用 Provider {expectedProviderCalls(props.batchCount)} 次 · 预算 = 候选数</small><small className="mode-help">{props.commitMode === 'auto' ? '连续自动：按章生成、评估、Commit 并应用叙事状态；每章结束后均可暂停或取消。' : '规则审批：合格自动 Commit 并应用叙事状态；不合格保留候选，转人工选择。'}</small></div>}</div></>}
{props.directorResult && <div className={`director-result ${props.directorResult.status}`}><div className="director-result-head"><span className={`director-badge ${props.directorResult.status}`}>{props.directorResult.status === 'committed' ? <CircleCheck size={13} /> : <AlertCircle size={13} />}{directorReasonLabel[props.directorResult.reason.code] ?? (props.directorResult.status === 'committed' ? '已提交' : '已暂停')}</span><small>{props.directorResult.mode === 'rules' ? '规则审批' : '连续自动'} · {props.directorResult.calls_made} 次调用 · {props.directorResult.provider_name ?? '未知供应商'}</small></div><p className="director-reason"><b>{props.directorResult.reason.code}</b>{props.directorResult.reason.detail}</p><div className="evidence-list">{props.directorResult.candidate_evidence.map(evidence => <div key={evidence.candidate.id} className="evidence-row"><span className={evidence.eligible ? 'eligible' : ''}>{evidence.eligible ? '合格' : '暂停'} · 候选 {evidence.index_in_batch != null ? evidence.index_in_batch + 1 : '—'}</span><i>overall {evidence.overall_score != null ? evidence.overall_score.toFixed(2) : '—'}</i><small>{evidence.rejection_codes.length > 0 ? evidence.rejection_codes.map(code => rejectionCodeLabel[code] ?? code).join(' · ') : '可自动采纳'}</small></div>)}</div></div>}
        <div className="bounded-run"><div className="bounded-run-head"><span>连续创作</span><small>{props.directorRun ? `第 ${Math.min(props.directorRun.completed_chapters + 1, props.directorRun.requested_chapters)}/${props.directorRun.requested_chapters} 章 · ${props.directorRunPhase}` : props.commitMode === 'manual' ? '人工审阅 · 后端驱动 · 最多 5 章' : '后端驱动 · 最多 5 章'}</small></div><div className="chapter-count-selector">{([1, 2, 3, 4, 5] as const).map(count => <button key={count} disabled={props.directorRunActive} className={props.runChapterCount === count ? 'active' : ''} onClick={() => props.setRunChapterCount(count)}>{count}</button>)}</div>{props.directorRun && <div className="run-progress"><i style={{ width: `${props.directorRun.completed_chapters / props.directorRun.requested_chapters * 100}%` }} /><span>{props.directorRun.status === 'completed' ? '全部章节已提交' : props.directorRun.status === 'failed' ? '运行失败 · Canon 未被修改' : props.directorRun.status === 'paused' ? `已暂停 · ${reasonLabel(props.directorRun.stop_reason)}` : props.directorRun.stop_request ? '正在安全停止…' : '运行中 · 可在章间安全暂停'}</span></div>}{props.directorRun && liveDraft && <div className="run-live"><span className="stream-orb" /><b>本章实时草稿</b><p>{liveDraft}<span className="stream-caret" /></p></div>}{props.directorRun?.status === 'awaiting_approval' && awaiting && <div className="awaiting-card"><div className="awaiting-head"><span className="director-badge awaiting"><CircleCheck size={13} />候选待审</span><small>已通过质量门槛 · 采纳后才写入 Canon</small></div><p className="awaiting-content">{awaiting.content}</p><div className="candidate-actions"><button className="secondary-button" disabled={props.accepting} onClick={props.onRejectAwaitingCandidate}>放弃并重写</button><button className="primary-button" disabled={props.accepting || props.dirty} onClick={props.onAcceptAwaitingCandidate}>{props.accepting ? <><LoaderCircle className="spin" size={15} />采纳中</> : <><GitCommitHorizontal size={15} />{props.dirty ? '等待正文保存' : '采纳为正文'}</>}</button></div></div>}<div className="run-controls">{props.directorRun?.status === 'paused' && <button onClick={props.onDirectorRunResume}>继续运行</button>}{props.directorRunActive && <button disabled={Boolean(props.directorRun?.stop_request)} onClick={props.onDirectorRunPause}>{props.directorRun?.stop_request ? '停止中…' : '在章间暂停'}</button>}{(props.directorRunActive || props.directorRun?.status === 'paused') && <button onClick={props.onDirectorRunCancel}>取消运行</button>}</div></div>
        <div className="agent-run"><div className="count-selector" aria-label="选择每章候选数量">{([2, 3] as const).map(count => <button key={count} disabled={props.directorRunActive} className={props.batchCount === count ? 'active' : ''} onClick={() => props.setBatchCount(count)}>{count} 个/章</button>)}</div><button className="primary-button" disabled={props.generating || props.directorBusy || props.directorRunActive || props.streaming || Boolean(batch)} onClick={props.onDirectorRunStart}>{props.directorRunActive ? <><LoaderCircle className="spin" size={16} />运行中 · 第 {Math.min(props.directorRun?.completed_chapters ?? 0 + 1, props.directorRun?.requested_chapters ?? 1)} 章</> : <><Play size={16} />{props.directorRun?.status === 'paused' ? '继续运行' : props.commitMode === 'manual' ? `连续创作 ${props.runChapterCount} 章 · 人工审阅` : props.commitMode === 'rules' ? `连续创作 ${props.runChapterCount} 章 · 规则审批` : `连续创作 ${props.runChapterCount} 章 · 自动提交`}</>}</button><button className="secondary-button stream-button" disabled={props.streaming || props.generating || props.directorBusy || props.directorRunActive} onClick={props.onStreamGenerate}>{props.streaming ? <><LoaderCircle className="spin" size={14} />续写中</> : <><WandSparkles size={14} />流式续写</>}</button><p className="cost-note">{props.directorRun ? `后端驱动：每章 ${props.directorRun.candidate_count} 次调用 · 质量门槛 ${props.directorRun.min_overall_score.toFixed(2)} · ${props.directorRun.mode === 'manual' ? '采纳前不写 Canon' : '合格即自动 Commit'}` : props.commitMode === 'manual' ? `每章 ${props.batchCount} 次调用 · 候选待你采纳后写入 Canon` : `每章 ${props.batchCount} 次调用 · 合格即自动 Commit · 不超过 ${props.runChapterCount} 章`}</p><div className="model-badge"><i />{providerLabel}</div></div>
      </aside>
    </div>
    <footer className="state-diff"><div><GitCommitHorizontal size={16} /><span><b>State Diff</b><small>{selectedCandidate ? `候选 ${selectedCandidate.index_in_batch + 1} 已选中 · 尚未进入 Canon` : batch ? '候选尚未进入 Canon' : props.lastState ? `revision ${props.lastState.chapter_revision} 已提交` : '等待第一次 Commit'}</small></span></div><div className="diff-items">{selectedCandidate ? <span><i className="plus">+</i>{selectedAddition.replace(/\s/g, '').length} 字待审内容</span> : batch ? <span><i>~</i>{batch.candidates.length} 个候选中</span> : props.lastState ? <><span><i className="plus">+</i>{props.lastState.state.word_count} 字 Canon</span><span><i>~</i>{props.lastState.state.introduced_facts[0] || '状态已更新'}</span></> : <span>暂无状态变更</span>}</div>{selectedCandidate && <button disabled={props.accepting || props.dirty} onClick={props.onAccept}>审阅并 Commit</button>}</footer>
  </section>
}


function NewBookDialog({ creating, error, providerName, onClose, onCreate }: { creating: boolean; error: string | null; providerName: string; onClose: () => void; onCreate: (input: ProjectCreate) => Promise<void> }) {
  const [title, setTitle] = useState('烬海回声')
  const [premise, setPremise] = useState('一艘失踪三年的科考船，突然开始向港口发送只属于一名调查员的私人记忆。')
  const [genre, setGenre] = useState('近未来悬疑')
  const submit = () => { if (title.trim()) void onCreate({ title: title.trim(), premise: premise.trim(), genre }) }
  return <div className="modal-backdrop" onMouseDown={event => event.target === event.currentTarget && onClose()}><div className="new-book-dialog"><div className="dialog-heading"><div><p className="eyebrow">NEW STORY · LOCAL FIRST</p><h2>这一次，想写一个怎样的故事？</h2></div><button className="icon-button" onClick={onClose}><X size={18} /></button></div><div className="creation-paths"><button className="active"><Sparkles size={20} /><b>从一个想法开始</b><small>立即创建 SQLite 项目与首章</small></button><button disabled><FileText size={20} /><b>导入已有大纲</b><small>下一纵切开放</small></button><button disabled><Bot size={20} /><b>交给 AI 导演</b><small>规则引擎接入后开放</small></button></div><label>书名<input className="dialog-input" value={title} maxLength={120} onChange={event => setTitle(event.target.value)} /></label><label>一句话想法<textarea value={premise} onChange={event => setPremise(event.target.value)} /></label><div className="quick-fields"><label>主要类型<select value={genre} onChange={event => setGenre(event.target.value)}><option>近未来悬疑</option><option>古风群像</option><option>奇幻冒险</option><option>现实情感</option></select></label><label>存储方式<select disabled value="SQLite"><option>SQLite</option></select></label><label>模型适配器<select disabled value={providerName}><option>{providerName}</option></select></label></div>{error && <div className="dialog-error"><AlertCircle size={14} />{error}</div>}<footer><button className="secondary-button" onClick={onClose}>稍后再说</button><button className="primary-button" disabled={creating || !title.trim()} onClick={submit}>{creating ? <LoaderCircle className="spin" size={16} /> : <Plus size={16} />}{creating ? '正在创建…' : '创建本地项目'}</button></footer></div></div>
}


declare global { interface Window { webkitAudioContext?: typeof AudioContext } }

export default App
