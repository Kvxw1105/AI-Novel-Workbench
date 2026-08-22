import type {
  AcceptResult,
  AppliedState,
  Blueprint,
  BlueprintAcceptResult,
  BlueprintCandidate,
  BlueprintSourceFormat,
  Candidate,
  CandidateBatch,
  CandidateListItem,
  Chapter,
  ChapterUpdate,
  DirectorStepRequest,
  DirectorStepResult,
  DirectorRun,
  DirectorRunAdvanceResult,
  DirectorRunRequest,
  Health,
  NarrativeStateSnapshot,
  Project,
  ProjectCreate,
  Readiness,
  StateAcceptResult,
  StateCandidate,
} from './types'


type Fetcher = (input: string | URL | Request, init?: RequestInit) => Promise<Response>


export class ApiError extends Error {
  status: number
  detail: unknown

  constructor(status: number, detail: unknown) {
    super(`local API request failed with status ${status}`)
    this.name = 'ApiError'
    this.status = status
    this.detail = detail
  }
}


export function createApiClient(
  baseUrl = import.meta.env.VITE_API_URL ?? 'http://127.0.0.1:8765',
  fetcher: Fetcher = fetch,
) {
  const request = async <T>(path: string, init?: RequestInit): Promise<T> => {
    const headers = new Headers(init?.headers)
    if (init?.body) headers.set('Content-Type', 'application/json')
    // Cross-origin intent header. Browsers cannot attach it without first
    // passing the CORS preflight (restricted to allowed dev origins), so the
    // API trusts its presence on mutating requests; non-browser callers (curl,
    // tests) send no Origin and are unaffected.
    headers.set('X-Requested-With', 'ai-novel-workbench')
    const response = await fetcher(`${baseUrl}${path}`, { ...init, headers })
    if (!response.ok) {
      // Resolve detail best-effort: if the body is not JSON (e.g. a reverse
      // proxy error page) we must still throw a stable ApiError rather than
      // letting response.json() surface a SyntaxError.
      let detail: unknown = null
      try {
        const parsed = await response.json()
        detail = parsed && typeof parsed === 'object' && 'detail' in (parsed as Record<string, unknown>)
          ? (parsed as Record<string, unknown>).detail
          : parsed
      } catch {
        detail = null
      }
      throw new ApiError(response.status, detail)
    }
    return (await response.json()) as T
  }

  return {
    health: () => request<Health>('/api/health'),
    readiness: () => request<Readiness>('/api/readiness'),
    listProjects: () => request<Project[]>('/api/projects'),
    getProject: (projectId: string) =>
      request<Project>(`/api/projects/${projectId}`),
    getProjectState: (projectId: string) =>
      request<NarrativeStateSnapshot>(`/api/projects/${projectId}/state`),
    createProject: (project: ProjectCreate) =>
      request<Project>('/api/projects', {
        method: 'POST',
        body: JSON.stringify(project),
      }),
    createChapter: (projectId: string) =>
      request<Chapter>(`/api/projects/${projectId}/chapters`, {
        method: 'POST',
      }),
    updateChapter: (chapterId: string, chapter: ChapterUpdate) =>
      request<Chapter>(`/api/chapters/${chapterId}`, {
        method: 'PATCH',
        body: JSON.stringify(chapter),
      }),
    generateCandidate: (chapterId: string, instruction: string) =>
      request<Candidate>(`/api/chapters/${chapterId}/candidates`, {
        method: 'POST',
        body: JSON.stringify({ instruction }),
      }),
    generateCandidates: (chapterId: string, instruction: string, count: number) =>
      request<CandidateBatch>(`/api/chapters/${chapterId}/candidates/batch`, {
        method: 'POST',
        body: JSON.stringify({ instruction, count }),
      }),
    listChapterCandidates: (chapterId: string) =>
      request<CandidateListItem[]>(`/api/chapters/${chapterId}/candidates`),
    rejectCandidate: (candidateId: string) =>
      request<Candidate>(`/api/candidates/${candidateId}/reject`, {
        method: 'POST',
      }),
    acceptCandidate: (candidateId: string) =>
      request<AcceptResult>(`/api/candidates/${candidateId}/accept`, {
        method: 'POST',
      }),
    generateBlueprintCandidate: (
      projectId: string,
      sourceText: string,
      sourceFormat: BlueprintSourceFormat,
    ) =>
      request<BlueprintCandidate>(`/api/projects/${projectId}/blueprint-candidates`, {
        method: 'POST',
        body: JSON.stringify({ source_text: sourceText, source_format: sourceFormat }),
      }),
    listBlueprintCandidates: (projectId: string) =>
      request<BlueprintCandidate[]>(`/api/projects/${projectId}/blueprint-candidates`),
    acceptBlueprintCandidate: (candidateId: string) =>
      request<BlueprintAcceptResult>(`/api/blueprint-candidates/${candidateId}/accept`, {
        method: 'POST',
      }),
    rejectBlueprintCandidate: (candidateId: string) =>
      request<BlueprintCandidate>(`/api/blueprint-candidates/${candidateId}/reject`, {
        method: 'POST',
      }),
    getBlueprint: (projectId: string) =>
      request<Blueprint>(`/api/projects/${projectId}/blueprint`),
    generateStateCandidate: (chapterId: string) =>
      request<StateCandidate>(`/api/chapters/${chapterId}/state-candidates`, {
        method: 'POST',
      }),
    listStateCandidates: (projectId: string) =>
      request<StateCandidate[]>(`/api/projects/${projectId}/state-candidates`),
    acceptStateCandidate: (candidateId: string) =>
      request<StateAcceptResult>(`/api/state-candidates/${candidateId}/accept`, {
        method: 'POST',
      }),
    rejectStateCandidate: (candidateId: string) =>
      request<StateCandidate>(`/api/state-candidates/${candidateId}/reject`, {
        method: 'POST',
      }),
    getAppliedState: (projectId: string) =>
      request<AppliedState>(`/api/projects/${projectId}/applied-state`),
    runDirectorStep: (chapterId: string, payload: DirectorStepRequest) =>
      request<DirectorStepResult>(`/api/chapters/${chapterId}/director-step`, {
        method: 'POST',
        body: JSON.stringify(payload),
      }),
    createDirectorRun: (projectId: string, payload: DirectorRunRequest) =>
      request<DirectorRun>(`/api/projects/${projectId}/director-runs`, {
        method: 'POST',
        body: JSON.stringify(payload),
      }),
    getDirectorRun: (runId: string) =>
      request<DirectorRun>(`/api/director-runs/${runId}`),
    advanceDirectorRun: (runId: string) =>
      request<DirectorRunAdvanceResult>(`/api/director-runs/${runId}/advance`, {
        method: 'POST',
      }),
    pauseDirectorRun: (runId: string) =>
      request<DirectorRun>(`/api/director-runs/${runId}/pause`, { method: 'POST' }),
    resumeDirectorRun: (runId: string) =>
      request<DirectorRun>(`/api/director-runs/${runId}/resume`, { method: 'POST' }),
    cancelDirectorRun: (runId: string) =>
      request<DirectorRun>(`/api/director-runs/${runId}/cancel`, { method: 'POST' }),
  }
}


export const apiClient = createApiClient()
