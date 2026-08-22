import { pausedStepToCandidateBatch } from './director'
import { mergeRunEvents } from './directorEvents'
import type {
  AcceptResult,
  AppliedState,
  Blueprint,
  BlueprintAcceptResult,
  BlueprintCandidate,
  Candidate,
  CandidateBatch,
  Chapter,
  DirectorRun,
  DirectorRunEvent,
  DirectorStepResult,
  NarrativeState,
  NarrativeStateSnapshot,
  Project,
  StateAcceptResult,
  StateCandidate,
} from './api/types'


export type WorkspaceState = {
  projects: Project[]
  activeProject: Project | null
  activeChapterId: string | null
  draftText: string
  dirty: boolean
  loading: boolean
  saving: boolean
  generating: boolean
  /** True while a streaming (SSE) candidate generation is in flight; the
   *  live text is accumulated in ``streamText`` and is never Canon. */
  streaming: boolean
  streamText: string
  /** Monotonic stream counter: identifies which started stream an arriving
   *  token/finish belongs to, so a late event from an older stream can never
   *  overwrite a newer one (same role as ``batchEpoch``). */
  streamEpoch: number
  accepting: boolean
  pendingCandidate: Candidate | null
  candidateBatch: CandidateBatch | null
  selectedCandidateId: string | null
  /** Monotonic generation counter: identifies which started batch an
   *  arriving batch response belongs to, so a late response from an older
   *  batch can never overwrite a newer one. */
  batchEpoch: number
  pendingBlueprint: BlueprintCandidate | null
  appliedBlueprint: Blueprint | null
  blueprintBusy: boolean
  lastStateSnapshot: NarrativeStateSnapshot | null
  stateCandidates: StateCandidate[]
  appliedState: AppliedState | null
  stateBusy: boolean
  /** True while an automatic-director step (rules/auto) is in flight; the
   *  run button is disabled while it is set, so a step never fires twice. */
  directorBusy: boolean
  /** Most recent director-step outcome for the current chapter (audit view). */
  directorResult: DirectorStepResult | null
  /** The active director run observed through its event ledger (null while
   *  the workspace has no live run). */
  directorRun: DirectorRun | null
  /** Events received so far for ``directorRun``, deduped by sequence. */
  directorRunEvents: DirectorRunEvent[]
  error: string | null
}


export type WorkspaceAction =
  | { type: 'loadStarted' }
  | { type: 'projectsLoaded'; projects: Project[] }
  | { type: 'projectSelected'; project: Project; stateSnapshot?: NarrativeStateSnapshot | null }
  | { type: 'projectRefreshed'; project: Project; chapterId: string }
  | { type: 'projectCreated'; project: Project }
  | { type: 'chapterSelected'; chapterId: string }
  | { type: 'chapterCreated'; chapter: Chapter }
  | { type: 'draftChanged'; text: string }
  | { type: 'saveStarted' }
  | { type: 'chapterSaved'; chapter: Chapter; savedText?: string }
  | { type: 'candidateGenerationStarted' }
  | { type: 'candidateGenerated'; candidate: Candidate }
  | { type: 'streamStarted'; chapterId: string; epoch: number }
  | { type: 'streamToken'; chapterId: string; epoch: number; text: string }
  | { type: 'streamFinished'; chapterId: string; epoch: number; candidate: Candidate }
  | { type: 'streamAborted'; chapterId: string; epoch: number }
  | { type: 'streamFailed'; chapterId: string; epoch: number; message: string }
  | { type: 'candidateAcceptanceStarted' }
  | { type: 'candidateAccepted'; result: AcceptResult }
  | { type: 'candidateCleared' }
  | { type: 'candidateBatchStarted'; chapterId: string; epoch: number }
  | { type: 'candidateBatchGenerated'; chapterId: string; batch: CandidateBatch; epoch: number }
  | { type: 'candidateBatchSelectionChanged'; candidateId: string }
  | { type: 'candidateDiscarded'; candidateId: string; chapterId: string }
  | { type: 'candidateBatchCleared'; chapterId: string }
  | { type: 'blueprintGenerationStarted' }
  | { type: 'blueprintGenerated'; candidate: BlueprintCandidate }
  | { type: 'blueprintApplyStarted' }
  | { type: 'blueprintApplied'; projectId: string; result: BlueprintAcceptResult }
  | { type: 'blueprintDiscarded' }
  | { type: 'blueprintLoaded'; projectId: string; blueprint: Blueprint | null }
  | { type: 'stateCandidatesLoaded'; projectId: string; candidates: StateCandidate[] }
  | { type: 'appliedStateLoaded'; projectId: string; appliedState: AppliedState | null }
  | { type: 'stateApplyStarted' }
  | { type: 'stateApplied'; projectId: string; result: StateAcceptResult }
  | { type: 'stateRejected'; projectId: string; candidateId: string }
  | { type: 'stateCandidateCreated'; projectId: string; candidate: StateCandidate }
  | { type: 'directorStepStarted'; chapterId: string }
  | { type: 'directorStepCommitted'; chapterId: string; result: DirectorStepResult }
  | { type: 'directorStepPaused'; chapterId: string; result: DirectorStepResult }
  | { type: 'directorStepFailed'; chapterId: string; message: string }
  | { type: 'directorRunDiscovered'; run: DirectorRun }
  | { type: 'directorRunUpdated'; run: DirectorRun }
  | { type: 'directorRunEventReceived'; event: DirectorRunEvent }
  | { type: 'directorRunCleared' }
  | { type: 'failed'; message: string }
  | { type: 'errorCleared' }


export const initialWorkspaceState: WorkspaceState = {
  projects: [],
  activeProject: null,
  activeChapterId: null,
  draftText: '',
  dirty: false,
  loading: false,
  saving: false,
  generating: false,
  streaming: false,
  streamText: '',
  streamEpoch: 0,
  accepting: false,
  pendingCandidate: null,
  candidateBatch: null,
  selectedCandidateId: null,
  batchEpoch: 0,
  pendingBlueprint: null,
  appliedBlueprint: null,
  blueprintBusy: false,
  lastStateSnapshot: null,
  stateCandidates: [],
  appliedState: null,
  stateBusy: false,
  directorBusy: false,
  directorResult: null,
  directorRun: null,
  directorRunEvents: [],
  error: null,
}


/** Shared save guard used by chapter switching and next-chapter creation:
 *  when the current draft is dirty it is flushed first; a failed save
 *  returns null so the caller can abort without losing the draft. */
export async function flushDirtyDraft(
  dirty: boolean,
  save: () => Promise<Chapter | null>,
): Promise<Chapter | null> {
  if (!dirty) return null
  return save()
}


/** Create the next chapter only after the current draft is flushed. A save
 *  failure (network, stale revision, ...) aborts before the API call and
 *  before any chapterCreated dispatch, so the current chapter keeps its
 *  unsaved draft and the active chapter never changes. */
export async function createNextChapterFlow(
  projectId: string,
  dirty: boolean,
  save: () => Promise<Chapter | null>,
  create: (projectId: string) => Promise<Chapter>,
  dispatch: (action: WorkspaceAction) => void,
): Promise<Chapter | null> {
  dispatch({ type: 'errorCleared' })
  const flushed = await flushDirtyDraft(dirty, save)
  if (dirty && !flushed) return null
  const created = await create(projectId)
  dispatch({ type: 'chapterCreated', chapter: created })
  return created
}


/** Switch to another chapter only after the current draft is flushed.
 *  A failed/stale save (or any save exception) aborts the switch: no
 *  chapterSelected is dispatched, so the active chapter, its unsaved
 *  draftText and the dirty flag are all preserved. Returns true when the
 *  switch happened, false when it was aborted. */
export async function switchChapterFlow(
  chapterId: string,
  dirty: boolean,
  save: () => Promise<Chapter | null>,
  dispatch: (action: WorkspaceAction) => void,
): Promise<boolean> {
  dispatch({ type: 'errorCleared' })
  let flushed: Chapter | null
  try {
    flushed = await flushDirtyDraft(dirty, save)
  } catch {
    // save() implementations normally catch and report their own errors and
    // return null; treat any unexpected exception identically as a failed
    // flush so the switch still aborts safely.
    flushed = null
  }
  if (dirty && !flushed) return false
  dispatch({ type: 'chapterSelected', chapterId })
  return true
}



function withChapter(project: Project, chapter: Chapter): Project {
  const exists = project.chapters.some(current => current.id === chapter.id)
  return {
    ...project,
    updated_at: chapter.updated_at,
    chapters: (exists
      ? project.chapters.map(current => current.id === chapter.id ? chapter : current)
      : [...project.chapters, chapter]
    ).toSorted((left, right) => left.number - right.number),
  }
}


function replaceProject(projects: Project[], project: Project): Project[] {
  const exists = projects.some(current => current.id === project.id)
  if (!exists) return [project, ...projects]
  return projects.map(current => current.id === project.id ? project : current)
}


/** Prepend a state candidate to the newest-first list, replacing any
 *  previous candidate with the same id (e.g. a re-generated one). */
function prependStateCandidate(candidates: StateCandidate[], candidate: StateCandidate): StateCandidate[] {
  return [candidate, ...candidates.filter(current => current.id !== candidate.id)]
}


export function workspaceReducer(
  state: WorkspaceState,
  action: WorkspaceAction,
): WorkspaceState {
  switch (action.type) {
    case 'loadStarted':
      return { ...state, loading: true, error: null }
    case 'projectsLoaded':
      return { ...state, projects: action.projects, loading: false, error: null }
    case 'projectSelected':
    case 'projectCreated': {
      const chapter = action.project.chapters[0]
      return {
        ...state,
        projects: replaceProject(state.projects, action.project),
        activeProject: action.project,
        activeChapterId: chapter?.id ?? null,
        draftText: chapter?.canon_text ?? '',
        dirty: false,
        loading: false,
        pendingCandidate: null,
        candidateBatch: null,
        selectedCandidateId: null,
        streaming: false,
        streamText: '',
        streamEpoch: 0,
        pendingBlueprint: null,
        appliedBlueprint: null,
        blueprintBusy: false,
        lastStateSnapshot: action.type === 'projectSelected'
          ? action.stateSnapshot ?? null
          : null,
        stateCandidates: [],
        appliedState: null,
        stateBusy: false,
        directorBusy: false,
        directorResult: null,
        directorRun: null,
        directorRunEvents: [],
        error: null,
      }
    }
    case 'projectRefreshed': {
      const activeChapter = action.project.chapters.find(
        chapter => chapter.id === action.chapterId,
      ) ?? action.project.chapters[0]
      if (state.activeProject?.id !== action.project.id) {
        return { ...state, projects: replaceProject(state.projects, action.project) }
      }
      return {
        ...state,
        projects: replaceProject(state.projects, action.project),
        activeProject: action.project,
        activeChapterId: activeChapter?.id ?? null,
        draftText: activeChapter?.canon_text ?? '',
        dirty: false,
        candidateBatch: null,
        selectedCandidateId: null,
        error: null,
      }
    }
    case 'chapterSelected': {
      if (!state.activeProject) return state
      const chapter = state.activeProject.chapters.find(
        item => item.id === action.chapterId,
      )
      if (!chapter) return state
      return {
        ...state,
        activeChapterId: chapter.id,
        draftText: chapter.canon_text,
        dirty: false,
        pendingCandidate: null,
        candidateBatch: null,
        selectedCandidateId: null,
        streaming: false,
        streamText: '',
        streamEpoch: 0,
        directorResult: null,
        error: null,
      }
    }
    case 'chapterCreated': {
      if (!state.activeProject) return state
      const alreadyIncluded = state.activeProject.chapters.some(
        item => item.id === action.chapter.id,
      )
      const project: Project = {
        ...state.activeProject,
        chapters: alreadyIncluded
          ? state.activeProject.chapters.map(item =>
              item.id === action.chapter.id ? action.chapter : item,
            )
          : [...state.activeProject.chapters, action.chapter],
      }
      return {
        ...state,
        projects: replaceProject(state.projects, project),
        activeProject: project,
        activeChapterId: action.chapter.id,
        draftText: action.chapter.canon_text,
        dirty: false,
        pendingCandidate: null,
        candidateBatch: null,
        selectedCandidateId: null,
        generating: false,
        streaming: false,
        streamText: '',
        streamEpoch: 0,
        // The previous chapter's audit card must not follow into the new one;
        // directorBusy is intentionally preserved so a still-in-flight step
        // keeps blocking a concurrent second step.
        directorResult: null,
        error: null,
      }
    }
    case 'draftChanged':
      return { ...state, draftText: action.text, dirty: true }
    case 'saveStarted':
      return { ...state, saving: true, error: null }
    case 'chapterSaved': {
      const isActiveChapter = action.chapter.id === state.activeChapterId
      // A save that completed for a chapter the user has since left must not
      // overwrite the currently edited draft/revision.
      if (!isActiveChapter) {
        const libraryProject = state.projects
          .map(project =>
            project.id === state.activeProject?.id
              ? withChapter(project, action.chapter)
              : project,
          )
        return { ...state, projects: libraryProject, saving: false, error: null }
      }
      if (!state.activeProject) return { ...state, saving: false }
      const project = withChapter(state.activeProject, action.chapter)
      const savedText = action.savedText ?? action.chapter.canon_text
      const draftUnchanged = state.draftText === savedText
      return {
        ...state,
        activeProject: project,
        projects: replaceProject(state.projects, project),
        draftText: draftUnchanged ? action.chapter.canon_text : state.draftText,
        dirty: !draftUnchanged,
        saving: false,
        error: null,
      }
    }
    case 'candidateGenerationStarted':
      return { ...state, generating: true, error: null }
    case 'candidateGenerated': {
      // A candidate arriving for a chapter the user has since left is not
      // shown against the new chapter.
      if (action.candidate.chapter_id !== state.activeChapterId) {
        return { ...state, generating: false, error: null }
      }
      return {
        ...state,
        pendingCandidate: action.candidate,
        generating: false,
        error: null,
      }
    }
    case 'streamStarted': {
      // A new stream supersedes any previous pending candidate, exactly like
      // a new batch replaces the old one: only the newest generation is
      // reviewable against the current canon revision.
      return {
        ...state,
        generating: true,
        streaming: true,
        streamText: '',
        streamEpoch: action.epoch,
        pendingCandidate: null,
        error: null,
      }
    }
    case 'streamToken': {
      // Tokens from a stream the user has since left, or from an older
      // stream, must never paint onto the current view.
      if (action.chapterId !== state.activeChapterId || action.epoch !== state.streamEpoch) {
        return state
      }
      return { ...state, streamText: state.streamText + action.text }
    }
    case 'streamFinished': {
      // A finish from a stream the user has since left, or from an older
      // stream, must not touch the current view — a newer stream owns the
      // streaming flags (mirrors the batch-epoch guard).
      if (action.chapterId !== state.activeChapterId || action.epoch !== state.streamEpoch) {
        return state
      }
      return {
        ...state,
        pendingCandidate: action.candidate,
        generating: false,
        streaming: false,
        streamText: '',
        error: null,
      }
    }
    case 'streamAborted': {
      // A user-aborted (or superseded) stream leaves no residue.
      if (action.chapterId !== state.activeChapterId || action.epoch !== state.streamEpoch) {
        return state
      }
      return { ...state, generating: false, streaming: false, streamText: '', error: null }
    }
    case 'streamFailed': {
      if (action.chapterId !== state.activeChapterId || action.epoch !== state.streamEpoch) {
        return state
      }
      return {
        ...state,
        generating: false,
        streaming: false,
        streamText: '',
        error: action.message,
      }
    }
    case 'candidateAcceptanceStarted':
      return { ...state, accepting: true, error: null }
    case 'candidateAccepted': {
      // An acceptance result for a chapter the user is no longer viewing is
      // applied to the library only, never to the current draft.
      const isActiveChapter = action.result.chapter.id === state.activeChapterId
      // The auto-generated narrative state candidate is project-level data,
      // so it joins the list regardless of the active chapter — but only for
      // the project the accept actually happened in.
      const stateCandidate = action.result.state_candidate
        && action.result.chapter.project_id === state.activeProject?.id
        ? action.result.state_candidate
        : null
      const stateCandidates = stateCandidate
        ? prependStateCandidate(state.stateCandidates, stateCandidate)
        : state.stateCandidates
      if (!isActiveChapter || !state.activeProject) {
        const libraryProject = state.projects
          .map(project =>
            project.id === state.activeProject?.id
              ? withChapter(project, action.result.chapter)
              : project,
          )
        return {
          ...state,
          projects: libraryProject,
          accepting: false,
          stateCandidates,
          error: null,
        }
      }
      const project = withChapter(state.activeProject, action.result.chapter)
      // An accepted candidate that belongs to the current batch retires the
      // whole batch: its siblings were generated from the same canon revision
      // and must not be accepted against the new revision.
      const acceptedFromBatch = state.candidateBatch?.candidates.some(
        candidate => candidate.id === action.result.candidate.id,
      ) ?? false
      return {
        ...state,
        activeProject: project,
        projects: replaceProject(state.projects, project),
        draftText: action.result.chapter.canon_text,
        dirty: false,
        accepting: false,
        pendingCandidate: null,
        candidateBatch: acceptedFromBatch ? null : state.candidateBatch,
        selectedCandidateId: acceptedFromBatch ? null : state.selectedCandidateId,
        lastStateSnapshot: action.result.state_snapshot,
        stateCandidates,
        error: null,
      }
    }
    case 'candidateCleared':
      return { ...state, pendingCandidate: null }
    case 'candidateBatchStarted':
      // A new batch starts from a clean slate: the previous batch (if any) is
      // replaced and the epoch moves on so late responses of the old batch are
      // recognised as stale.
      return {
        ...state,
        generating: true,
        candidateBatch: null,
        selectedCandidateId: null,
        batchEpoch: action.epoch,
        error: null,
      }
    case 'candidateBatchGenerated': {
      // A batch for a chapter the user has since left must not be painted
      // onto the new chapter; like candidateGenerated, the stale response
      // still clears the global generating flag.
      if (action.chapterId !== state.activeChapterId) {
        return { ...state, generating: false, error: null }
      }
      // A response from an older batch of the same chapter is stale: a newer
      // batch is still in flight and owns the generating flag.
      if (action.epoch !== state.batchEpoch) {
        return state
      }
      return {
        ...state,
        candidateBatch: action.batch,
        selectedCandidateId: null,
        generating: false,
        error: null,
      }
    }
    case 'candidateBatchSelectionChanged': {
      if (!state.candidateBatch) return state
      const exists = state.candidateBatch.candidates.some(
        candidate => candidate.id === action.candidateId,
      )
      if (!exists) return state
      return { ...state, selectedCandidateId: action.candidateId }
    }
    case 'candidateDiscarded': {
      // A rejection recorded after the user left the chapter (typically a late
      // reject response) must not prune the current chapter's batch.
      if (action.chapterId !== state.activeChapterId || !state.candidateBatch) {
        return state
      }
      const remaining = state.candidateBatch.candidates.filter(
        candidate => candidate.id !== action.candidateId,
      )
      if (remaining.length === 0) {
        return { ...state, candidateBatch: null, selectedCandidateId: null }
      }
      return {
        ...state,
        candidateBatch: { ...state.candidateBatch, candidates: remaining },
        selectedCandidateId:
          state.selectedCandidateId === action.candidateId
            ? null
            : state.selectedCandidateId,
      }
    }
    case 'candidateBatchCleared': {
      if (action.chapterId !== state.activeChapterId) return state
      return { ...state, candidateBatch: null, selectedCandidateId: null }
    }
    case 'blueprintGenerationStarted':
      return { ...state, blueprintBusy: true, error: null }
    case 'blueprintGenerated': {
      // A blueprint candidate for a project the user has since left is not
      // surfaced against the new project; only the busy flag resets.
      if (action.candidate.project_id !== state.activeProject?.id) {
        return { ...state, blueprintBusy: false, error: null }
      }
      return {
        ...state,
        pendingBlueprint: action.candidate,
        blueprintBusy: false,
        error: null,
      }
    }
    case 'blueprintApplyStarted':
      return { ...state, blueprintBusy: true, error: null }
    case 'blueprintApplied': {
      // A late accept response for a project the user has since left must not
      // paint that project's blueprint onto the current project; only the
      // busy flag resets.
      if (action.projectId !== state.activeProject?.id) {
        return { ...state, blueprintBusy: false, error: null }
      }
      return {
        ...state,
        appliedBlueprint: action.result.blueprint,
        pendingBlueprint: null,
        blueprintBusy: false,
        error: null,
      }
    }
    case 'blueprintDiscarded':
      return { ...state, pendingBlueprint: null, blueprintBusy: false, error: null }
    case 'blueprintLoaded': {
      // Same ownership guard as blueprintApplied: a load that resolves after
      // the user switched projects must not overwrite the current project's
      // applied blueprint.
      if (action.projectId !== state.activeProject?.id) {
        return { ...state, blueprintBusy: false, error: null }
      }
      return { ...state, appliedBlueprint: action.blueprint, blueprintBusy: false, error: null }
    }
    case 'stateCandidatesLoaded': {
      // A candidate list that resolves after the user switched projects must
      // not paint the old project's candidates onto the current one.
      if (action.projectId !== state.activeProject?.id) return state
      return { ...state, stateCandidates: action.candidates, error: null }
    }
    case 'appliedStateLoaded': {
      // Same ownership guard as stateCandidatesLoaded.
      if (action.projectId !== state.activeProject?.id) return state
      return { ...state, appliedState: action.appliedState, error: null }
    }
    case 'stateApplyStarted':
      return { ...state, stateBusy: true, error: null }
    case 'stateApplied': {
      // A late accept response for a project the user has since left must not
      // update the current project's applied state; only the busy flag resets.
      if (action.projectId !== state.activeProject?.id) {
        return { ...state, stateBusy: false, error: null }
      }
      return {
        ...state,
        appliedState: action.result.applied_state,
        stateCandidates: state.stateCandidates.map(candidate =>
          candidate.id === action.result.candidate.id ? action.result.candidate : candidate,
        ),
        stateBusy: false,
        error: null,
      }
    }
    case 'stateRejected': {
      // Best-effort rejection answer: ignore it for a project the user left.
      if (action.projectId !== state.activeProject?.id) return state
      return {
        ...state,
        stateCandidates: state.stateCandidates.map(candidate =>
          candidate.id === action.candidateId
            ? { ...candidate, status: 'rejected' as const }
            : candidate,
        ),
        error: null,
      }
    }
    case 'stateCandidateCreated': {
      // A regenerated candidate for a project the user has since left is not
      // surfaced against the current project.
      if (action.projectId !== state.activeProject?.id) return state
      return {
        ...state,
        stateCandidates: prependStateCandidate(state.stateCandidates, action.candidate),
        error: null,
      }
    }
    case 'directorStepStarted': {
      // A step fired for a chapter the user has since left owns no state here;
      // its result is gated by the same chapter check below.
      if (action.chapterId !== state.activeChapterId) return state
      return { ...state, directorBusy: true, error: null }
    }
    case 'directorStepPaused': {
      // A paused step for a chapter the user has since left must not paint its
      // evidence batch or audit trail onto the current chapter.
      if (action.chapterId !== state.activeChapterId) {
        return { ...state, directorBusy: false, error: null }
      }
      // Rebuild the candidate review from the audit evidence: the candidates
      // are still pending server-side, so the user can pick one and commit it
      // manually — the pause hand-off degrades into the manual flow.
      return {
        ...state,
        candidateBatch: pausedStepToCandidateBatch(action.result),
        selectedCandidateId: null,
        directorBusy: false,
        directorResult: action.result,
        error: null,
      }
    }
    case 'directorStepCommitted': {
      const accept = action.result.accept
      if (!accept) {
        // Defensive: an accept payload is part of the committed contract;
        // without one there is nothing to apply — just release the lock.
        return { ...state, directorBusy: false, error: null }
      }
      const ownerId = accept.chapter.project_id
      const onActiveProject = state.activeProject?.id === ownerId
      const onActiveChapter = accept.chapter.id === state.activeChapterId
      // The backend auto-applies the narrative state whenever result.state is
      // present; a candidate already applied server-side must never re-surface
      // as pending. Only when the auto-apply was skipped (state == null) does
      // the pending state candidate need a manual hand-off — and only in the
      // project that owns the accept.
      const stateCandidate = accept.state_candidate
        && action.result.state == null
        && onActiveProject
        ? accept.state_candidate
        : null
      const stateCandidates = stateCandidate
        ? prependStateCandidate(state.stateCandidates, stateCandidate)
        : state.stateCandidates
      if (onActiveProject && state.activeProject) {
        // The owner project is what the user is viewing: the chapter must be
        // refreshed there no matter which chapter it belongs to.
        const project = withChapter(state.activeProject, accept.chapter)
        if (onActiveChapter) {
          // The active chapter of the active project — the full apply.
          return {
            ...state,
            activeProject: project,
            projects: replaceProject(state.projects, project),
            draftText: accept.chapter.canon_text,
            dirty: false,
            // The whole batch was consumed by the single automatic accept.
            candidateBatch: null,
            selectedCandidateId: null,
            lastStateSnapshot: accept.state_snapshot,
            appliedState: action.result.state ?? state.appliedState,
            stateCandidates,
            directorBusy: false,
            directorResult: action.result,
            error: null,
          }
        }
        // Same project, but the user has since switched to another chapter:
        // refresh the winner chapter in the active project without touching
        // the current draft, candidate batch or audit trail.
        return {
          ...state,
          activeProject: project,
          projects: replaceProject(state.projects, project),
          stateCandidates,
          directorBusy: false,
          error: null,
        }
      }
      // The owner is a different project (or none is open): update the owning
      // project in the library only — never the current view's chapter, state
      // candidates, applied state or audit trail.
      return {
        ...state,
        projects: state.projects.map(project =>
          project.id === ownerId ? withChapter(project, accept.chapter) : project,
        ),
        directorBusy: false,
        error: null,
      }
    }
    case 'directorStepFailed': {
      // A failure for a chapter the user has since left only releases the
      // lock — the error belonged to that step, not the current view.
      if (action.chapterId !== state.activeChapterId) {
        return { ...state, directorBusy: false }
      }
      return { ...state, directorBusy: false, error: action.message }
    }
    case 'directorRunDiscovered':
    case 'directorRunUpdated': {
      // Run-level data is only meaningful for the project the workspace is
      // viewing; events from another project are ignored.
      if (action.run.project_id !== state.activeProject?.id) return state
      return { ...state, directorRun: action.run, error: null }
    }
    case 'directorRunEventReceived': {
      const run = state.directorRun
      // Events from a stale run (different id or different project) never
      // paint onto the current view.
      if (!run || action.event.run_id !== run.id) return state
      return {
        ...state,
        directorRunEvents: mergeRunEvents(state.directorRunEvents, [action.event]),
      }
    }
    case 'directorRunCleared':
      return { ...state, directorRun: null, directorRunEvents: [] }
    case 'failed':
      return {
        ...state,
        loading: false,
        saving: false,
        generating: false,
        accepting: false,
        blueprintBusy: false,
        stateBusy: false,
        directorBusy: false,
        error: action.message,
      }
    case 'errorCleared':
      return { ...state, error: null }
  }
}


/** A narrative state is stale when the stored canonical fingerprint — every
 *  chapter revision up to and including the source chapter, which the
 *  extracted facts were derived from — no longer matches the project's
 *  current Canon. Editing any earlier chapter therefore makes the state
 *  stale. Applied states without a fingerprint (legacy rows) are never
 *  treated as fresh. A missing applied state is never stale. */
export function isAppliedStateStale(
  applied: AppliedState | null,
  project: Project | null,
): boolean {
  if (!applied) return false
  const fingerprint = applied.canon_fingerprint
  if (!fingerprint) return true
  const current = new Map<string, number>(
    (project?.chapters ?? []).map(chapter => [chapter.id, chapter.revision]),
  )
  return fingerprint.some(
    ([chapterId, revision]) => current.get(chapterId) !== revision,
  )
}


export type NarrativeStateDiff = {
  characters: Array<{ name: string; before: string | null; after: string | null }>
  addedWorldFacts: string[]
  removedWorldFacts: string[]
  addedPlotThreads: string[]
  removedPlotThreads: string[]
  addedForeshadows: string[]
  removedForeshadows: string[]
}


function distinct(values: string[]): string[] {
  return [...new Set(values)]
}


function addedItems(before: string[], after: string[]): string[] {
  const beforeSet = new Set(before)
  return distinct(after.filter(item => !beforeSet.has(item)))
}


function removedItems(before: string[], after: string[]): string[] {
  const afterSet = new Set(after)
  return distinct(before.filter(item => !afterSet.has(item)))
}


/** Character knowledge aligns by name (a missing side is null); string
 *  lists are set-differenced with the added side keeping its order. */
export function diffNarrativeState(
  before: NarrativeState | null,
  after: NarrativeState,
): NarrativeStateDiff {
  const names = distinct([
    ...after.characters.map(character => character.name),
    ...(before?.characters.map(character => character.name) ?? []),
  ])
  return {
    characters: names.map(name => ({
      name,
      before: before?.characters.find(character => character.name === name)?.knowledge ?? null,
      after: after.characters.find(character => character.name === name)?.knowledge ?? null,
    })),
    addedWorldFacts: addedItems(before?.world_facts ?? [], after.world_facts),
    removedWorldFacts: removedItems(before?.world_facts ?? [], after.world_facts),
    addedPlotThreads: addedItems(before?.plot_threads ?? [], after.plot_threads),
    removedPlotThreads: removedItems(before?.plot_threads ?? [], after.plot_threads),
    addedForeshadows: addedItems(before?.foreshadows ?? [], after.foreshadows),
    removedForeshadows: removedItems(before?.foreshadows ?? [], after.foreshadows),
  }
}
