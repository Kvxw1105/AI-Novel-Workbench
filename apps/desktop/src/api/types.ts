export type Chapter = {
  id: string
  project_id: string
  number: number
  title: string
  canon_text: string
  revision: number
  created_at: string
  updated_at: string
}

export type Project = {
  id: string
  title: string
  premise: string
  genre: string
  created_at: string
  updated_at: string
  chapters: Chapter[]
}

export type CandidateStatus = 'pending' | 'accepted' | 'rejected'

export type Candidate = {
  id: string
  chapter_id: string
  instruction: string
  content: string
  source_revision: number
  status: CandidateStatus
  created_at: string
  accepted_at: string | null
}

export type Commit = {
  id: string
  chapter_id: string
  candidate_id: string
  chapter_revision: number
  rollback_text: string
  committed_text: string
  created_at: string
}

export type NarrativeStateSnapshot = {
  id: string
  project_id: string
  chapter_id: string
  chapter_revision: number
  state: {
    chapter_revision: number
    word_count: number
    active_characters: string[]
    introduced_facts: string[]
  }
  created_at: string
}

export type AcceptResult = {
  chapter: Chapter
  candidate: Candidate
  commit: Commit
  state_snapshot: NarrativeStateSnapshot
}

export type ProjectCreate = Pick<Project, 'title' | 'premise' | 'genre'>

export type ChapterUpdate = Pick<Chapter, 'title' | 'canon_text'> & {
  expected_revision: number
}

export type Health = {
  status: 'ok'
  storage: 'sqlite'
  model_provider: string
}

