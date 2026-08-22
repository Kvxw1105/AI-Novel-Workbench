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
  state_candidate: StateCandidate | null
}

export type NarrativeStateCharacter = {
  name: string
  knowledge: string
}

export type NarrativeState = {
  characters: NarrativeStateCharacter[]
  world_facts: string[]
  plot_threads: string[]
  foreshadows: string[]
}

export type StateCandidate = {
  id: string
  project_id: string
  chapter_id: string
  chapter_revision: number
  source_commit_id: string | null
  state: NarrativeState
  status: CandidateStatus
  created_at: string
  accepted_at: string | null
  /** Every Canon chapter revision up to (and including) the source chapter
   *  the state was derived from; null marks a legacy pre-fingerprint row. */
  canon_fingerprint: Array<[string, number]> | null
}

export type AppliedState = {
  id: string
  project_id: string
  version: number
  state: NarrativeState
  source_candidate_id: string
  source_chapter_id: string
  source_chapter_revision: number
  source_commit_id: string | null
  created_at: string
  updated_at: string
  stale: boolean
  /** Same canonical dependency fingerprint as the applied candidate. */
  canon_fingerprint: Array<[string, number]> | null
}

export type StateAcceptResult = {
  applied_state: AppliedState
  candidate: StateCandidate
}

export type EvaluatorDimension = {
  name: string
  score: number
  status: 'pass' | 'warn' | 'fail' | 'na'
  detail: string
  evidence: Record<string, unknown>
}

export type CandidateMetrics = {
  evaluator_version: string
  is_heuristic: boolean
  disclaimer: string
  overall_score: number
  dimensions: EvaluatorDimension[]
  issues: string[]
  /** True when the input exceeded the evaluation window: scores describe the
   *  sampled prefix, and issues carry a "sampled:" entry. */
  sampled: boolean
  sampled_input_chars: number
  evaluated_at: string
}

/** A candidate produced as part of a multi-candidate batch generation. */
export type GeneratorCandidate = Candidate & {
  index_in_batch: number
  metrics: CandidateMetrics | null
}

export type CandidateBatch = {
  chapter_id: string
  /** Unique id of this generation request; two identical requests have
   *  different batch_id but may share batch_fingerprint. */
  batch_id: string
  source_revision: number
  requested_count: number
  calls_made: number
  provider_name: string
  batch_fingerprint: string
  warnings: string[]
  candidates: GeneratorCandidate[]
}

export type CandidateListItem = {
  candidate: Candidate
  context: {
    batch_id: string
    batch_fingerprint: string
    index_in_batch: number
    requested_count: number
    provider_name: string
    calls_made: number
    instruction: string
    created_at: string
  } | null
  metrics: CandidateMetrics | null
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

export type Readiness = {
  status: 'ready' | 'not_ready'
  model: {
    provider: string
    configured: boolean
    config_required: boolean
  }
  checks: {
    database: 'ok' | 'fail'
    model_config: 'ok' | 'missing_config'
  }
}

export type BlueprintSourceFormat = 'markdown' | 'plain_text'

export type BlueprintCharacter = {
  name: string
  role: string
  summary: string
}

export type BlueprintChapterPlan = {
  number: number
  title: string
  summary: string
}

export type BlueprintCandidateStatus = 'pending' | 'accepted' | 'rejected'

export type BlueprintCandidate = {
  id: string
  project_id: string
  premise: string
  characters: BlueprintCharacter[]
  world_rules: string[]
  chapter_plans: BlueprintChapterPlan[]
  source_text: string
  source_format: BlueprintSourceFormat
  status: BlueprintCandidateStatus
  created_at: string
  accepted_at: string | null
}

export type Blueprint = {
  id: string
  project_id: string
  revision: number
  premise: string
  characters: BlueprintCharacter[]
  world_rules: string[]
  chapter_plans: BlueprintChapterPlan[]
  source_text: string
  source_format: BlueprintSourceFormat
  candidate_id: string
  created_at: string
  updated_at: string
}

export type BlueprintAcceptResult = {
  blueprint: Blueprint
  candidate: BlueprintCandidate
}

