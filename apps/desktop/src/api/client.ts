import type {
  AcceptResult,
  Candidate,
  Chapter,
  ChapterUpdate,
  Health,
  NarrativeStateSnapshot,
  Project,
  ProjectCreate,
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
    const response = await fetcher(`${baseUrl}${path}`, { ...init, headers })
    const payload = await response.json()
    if (!response.ok) {
      const detail = payload && typeof payload === 'object' && 'detail' in payload
        ? payload.detail
        : payload
      throw new ApiError(response.status, detail)
    }
    return payload as T
  }

  return {
    health: () => request<Health>('/api/health'),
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
    acceptCandidate: (candidateId: string) =>
      request<AcceptResult>(`/api/candidates/${candidateId}/accept`, {
        method: 'POST',
      }),
  }
}


export const apiClient = createApiClient()
