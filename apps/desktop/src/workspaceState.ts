import type {
  AcceptResult,
  Candidate,
  Chapter,
  NarrativeStateSnapshot,
  Project,
} from './api/types'


export type WorkspaceState = {
  projects: Project[]
  activeProject: Project | null
  draftText: string
  dirty: boolean
  loading: boolean
  saving: boolean
  generating: boolean
  accepting: boolean
  pendingCandidate: Candidate | null
  lastStateSnapshot: NarrativeStateSnapshot | null
  error: string | null
}


export type WorkspaceAction =
  | { type: 'loadStarted' }
  | { type: 'projectsLoaded'; projects: Project[] }
  | { type: 'projectSelected'; project: Project; stateSnapshot?: NarrativeStateSnapshot | null }
  | { type: 'projectCreated'; project: Project }
  | { type: 'draftChanged'; text: string }
  | { type: 'saveStarted' }
  | { type: 'chapterSaved'; chapter: Chapter; savedText?: string }
  | { type: 'candidateGenerationStarted' }
  | { type: 'candidateGenerated'; candidate: Candidate }
  | { type: 'candidateAcceptanceStarted' }
  | { type: 'candidateAccepted'; result: AcceptResult }
  | { type: 'candidateCleared' }
  | { type: 'failed'; message: string }
  | { type: 'errorCleared' }


export const initialWorkspaceState: WorkspaceState = {
  projects: [],
  activeProject: null,
  draftText: '',
  dirty: false,
  loading: false,
  saving: false,
  generating: false,
  accepting: false,
  pendingCandidate: null,
  lastStateSnapshot: null,
  error: null,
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
        draftText: chapter?.canon_text ?? '',
        dirty: false,
        loading: false,
        pendingCandidate: null,
        lastStateSnapshot: action.type === 'projectSelected'
          ? action.stateSnapshot ?? null
          : null,
        error: null,
      }
    }
    case 'draftChanged':
      return { ...state, draftText: action.text, dirty: true }
    case 'saveStarted':
      return { ...state, saving: true, error: null }
    case 'chapterSaved': {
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
    case 'candidateGenerated':
      return {
        ...state,
        pendingCandidate: action.candidate,
        generating: false,
        error: null,
      }
    case 'candidateAcceptanceStarted':
      return { ...state, accepting: true, error: null }
    case 'candidateAccepted': {
      if (!state.activeProject) return { ...state, accepting: false }
      const project = withChapter(state.activeProject, action.result.chapter)
      return {
        ...state,
        activeProject: project,
        projects: replaceProject(state.projects, project),
        draftText: action.result.chapter.canon_text,
        dirty: false,
        accepting: false,
        pendingCandidate: null,
        lastStateSnapshot: action.result.state_snapshot,
        error: null,
      }
    }
    case 'candidateCleared':
      return { ...state, pendingCandidate: null }
    case 'failed':
      return {
        ...state,
        loading: false,
        saving: false,
        generating: false,
        accepting: false,
        error: action.message,
      }
    case 'errorCleared':
      return { ...state, error: null }
  }
}
