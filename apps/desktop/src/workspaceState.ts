import type {
  AcceptResult,
  Blueprint,
  BlueprintAcceptResult,
  BlueprintCandidate,
  Candidate,
  CandidateBatch,
  Chapter,
  NarrativeStateSnapshot,
  Project,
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
  error: string | null
}


export type WorkspaceAction =
  | { type: 'loadStarted' }
  | { type: 'projectsLoaded'; projects: Project[] }
  | { type: 'projectSelected'; project: Project; stateSnapshot?: NarrativeStateSnapshot | null }
  | { type: 'projectCreated'; project: Project }
  | { type: 'chapterSelected'; chapterId: string }
  | { type: 'chapterCreated'; chapter: Chapter }
  | { type: 'draftChanged'; text: string }
  | { type: 'saveStarted' }
  | { type: 'chapterSaved'; chapter: Chapter; savedText?: string }
  | { type: 'candidateGenerationStarted' }
  | { type: 'candidateGenerated'; candidate: Candidate }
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
  accepting: false,
  pendingCandidate: null,
  candidateBatch: null,
  selectedCandidateId: null,
  batchEpoch: 0,
  pendingBlueprint: null,
  appliedBlueprint: null,
  blueprintBusy: false,
  lastStateSnapshot: null,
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
  return {
    ...project,
    updated_at: chapter.updated_at,
    chapters: project.chapters.map(current =>
      current.id === chapter.id ? chapter : current,
    ),
  }
}


function replaceProject(projects: Project[], project: Project): Project[] {
  const exists = projects.some(current => current.id === project.id)
  if (!exists) return [project, ...projects]
  return projects.map(current => current.id === project.id ? project : current)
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
        pendingBlueprint: null,
        appliedBlueprint: null,
        blueprintBusy: false,
        lastStateSnapshot: action.type === 'projectSelected'
          ? action.stateSnapshot ?? null
          : null,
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
    case 'candidateAcceptanceStarted':
      return { ...state, accepting: true, error: null }
    case 'candidateAccepted': {
      // An acceptance result for a chapter the user is no longer viewing is
      // applied to the library only, never to the current draft.
      const isActiveChapter = action.result.chapter.id === state.activeChapterId
      if (!isActiveChapter || !state.activeProject) {
        const libraryProject = state.projects
          .map(project =>
            project.id === state.activeProject?.id
              ? withChapter(project, action.result.chapter)
              : project,
          )
        return { ...state, projects: libraryProject, accepting: false, error: null }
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
    case 'failed':
      return {
        ...state,
        loading: false,
        saving: false,
        generating: false,
        accepting: false,
        blueprintBusy: false,
        error: action.message,
      }
    case 'errorCleared':
      return { ...state, error: null }
  }
}
