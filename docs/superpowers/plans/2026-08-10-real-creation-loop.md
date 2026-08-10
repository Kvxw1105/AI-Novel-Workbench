# Real Creation Loop Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build a local-first vertical slice where a novel and chapter persist in SQLite, a replaceable model adapter creates a candidate, the author accepts it as Canon, and a Narrative State snapshot is recorded atomically.

**Architecture:** `apps/api` is a FastAPI sidecar using Python's `sqlite3` behind a focused repository/service boundary. `apps/desktop` calls the sidecar through a typed API client; the existing visual shell becomes a real project/workspace client. Candidate generation is provider-neutral: a deterministic local adapter is always available, while provider configuration remains outside the database and repository.

**Tech Stack:** Python 3.12+, FastAPI 0.141.1, SQLite, Pydantic, pytest 9.1.1, React 19, TypeScript 6, Vite 8.

---

### Task 1: SQLite schema and project repository

**Files:**
- Create: `apps/api/requirements.txt`
- Create: `apps/api/src/novel_workbench/database.py`
- Create: `apps/api/src/novel_workbench/repository.py`
- Create: `apps/api/tests/test_repository.py`

- [ ] **Step 1: Write the failing repository test**

```python
def test_create_project_persists_first_chapter(repository):
    project = repository.create_project(
        title="烬海回声",
        premise="失踪科考船发送调查员的私人记忆",
        genre="近未来悬疑",
    )
    loaded = repository.get_project(project.id)
    assert loaded.title == "烬海回声"
    assert loaded.chapters[0].number == 1
    assert loaded.chapters[0].title == "未命名章节"
```

- [ ] **Step 2: Run the test and verify RED**

Run: `python -m pytest apps/api/tests/test_repository.py -q`

Expected: collection fails because `novel_workbench.repository` does not exist.

- [ ] **Step 3: Implement the schema and repository**

Create tables for `projects`, `chapters`, `candidates`, `commits`, and `narrative_state_snapshots`. Enable foreign keys and WAL. Repository methods return immutable dataclasses and accept an injected database path so every test uses a temporary database.

```sql
CREATE TABLE projects (
  id TEXT PRIMARY KEY,
  title TEXT NOT NULL,
  premise TEXT NOT NULL DEFAULT '',
  genre TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);
CREATE TABLE chapters (
  id TEXT PRIMARY KEY,
  project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
  number INTEGER NOT NULL,
  title TEXT NOT NULL,
  canon_text TEXT NOT NULL DEFAULT '',
  revision INTEGER NOT NULL DEFAULT 0,
  UNIQUE(project_id, number)
);
```

- [ ] **Step 4: Run the repository test and verify GREEN**

Run: `python -m pytest apps/api/tests/test_repository.py -q`

Expected: `1 passed`.

- [ ] **Step 5: Commit**

```bash
git add apps/api
git commit -m "Add SQLite project repository"
```

### Task 2: Candidate and atomic Canon commit service

**Files:**
- Create: `apps/api/src/novel_workbench/models.py`
- Create: `apps/api/src/novel_workbench/service.py`
- Modify: `apps/api/src/novel_workbench/repository.py`
- Create: `apps/api/tests/test_creation_service.py`

- [ ] **Step 1: Write failing service tests**

```python
def test_generated_candidate_does_not_change_canon(service, repository, project):
    candidate = service.generate_candidate(project.chapter_id, "推进未知威胁")
    assert candidate.status == "pending"
    assert repository.get_chapter(project.chapter_id).canon_text == ""

def test_accept_candidate_commits_canon_and_state_atomically(service, repository, project):
    candidate = service.generate_candidate(project.chapter_id, "推进未知威胁")
    result = service.accept_candidate(candidate.id)
    chapter = repository.get_chapter(project.chapter_id)
    assert chapter.canon_text == candidate.content
    assert chapter.revision == 1
    assert result.state_snapshot.chapter_revision == 1
    assert result.commit.rollback_text == ""
```

- [ ] **Step 2: Run the tests and verify RED**

Run: `python -m pytest apps/api/tests/test_creation_service.py -q`

Expected: collection fails because `CreationService` is missing.

- [ ] **Step 3: Implement provider-neutral generation and commit**

Define `ModelAdapter.generate(context, instruction) -> str`. Implement `DeterministicModelAdapter` using chapter context and instruction. `accept_candidate` opens one SQLite transaction that updates `chapters`, marks the candidate accepted, appends `commits`, and appends a derived state snapshot.

State JSON must include:

```json
{
  "chapter_revision": 1,
  "word_count": 128,
  "active_characters": ["沈砚"],
  "introduced_facts": ["陌生频段持续广播"]
}
```

- [ ] **Step 4: Run all service tests and verify GREEN**

Run: `python -m pytest apps/api/tests -q`

Expected: all tests pass.

- [ ] **Step 5: Commit**

```bash
git add apps/api
git commit -m "Add candidate and Canon commit service"
```

### Task 3: FastAPI contract

**Files:**
- Create: `apps/api/src/novel_workbench/api.py`
- Create: `apps/api/src/novel_workbench/schemas.py`
- Create: `apps/api/src/novel_workbench/__init__.py`
- Create: `apps/api/tests/test_api.py`

- [ ] **Step 1: Write failing API flow test**

```python
def test_real_creation_flow(client):
    created = client.post("/api/projects", json={
        "title": "烬海回声",
        "premise": "失踪科考船发送私人记忆",
        "genre": "近未来悬疑",
    })
    assert created.status_code == 201
    chapter_id = created.json()["chapters"][0]["id"]
    candidate = client.post(f"/api/chapters/{chapter_id}/candidates", json={
        "instruction": "推进未知威胁"
    })
    assert candidate.status_code == 201
    accepted = client.post(f"/api/candidates/{candidate.json()['id']}/accept")
    assert accepted.status_code == 200
    assert accepted.json()["chapter"]["revision"] == 1
```

- [ ] **Step 2: Run the API test and verify RED**

Run: `python -m pytest apps/api/tests/test_api.py -q`

Expected: import fails because the FastAPI application is missing.

- [ ] **Step 3: Implement routes and error mapping**

Expose:

```text
GET    /api/health
GET    /api/projects
POST   /api/projects
GET    /api/projects/{project_id}
PATCH  /api/chapters/{chapter_id}
POST   /api/chapters/{chapter_id}/candidates
POST   /api/candidates/{candidate_id}/accept
```

Map missing resources to `404`, stale candidate revisions to `409`, and invalid input to `422`. Allow only local development origins through CORS.

- [ ] **Step 4: Run the full backend suite and verify GREEN**

Run: `python -m pytest apps/api/tests -q`

Expected: all tests pass.

- [ ] **Step 5: Commit**

```bash
git add apps/api
git commit -m "Expose local creation API"
```

### Task 4: Typed desktop client and real workspace state

**Files:**
- Create: `apps/desktop/src/api/types.ts`
- Create: `apps/desktop/src/api/client.ts`
- Create: `apps/desktop/src/api/client.test.ts`
- Modify: `apps/desktop/src/App.tsx`
- Modify: `apps/desktop/src/App.css`
- Modify: `apps/desktop/package.json`
- Modify: `package.json`

- [ ] **Step 1: Write failing API client tests**

```typescript
it('creates a candidate through the sidecar contract', async () => {
  const fetcher = vi.fn().mockResolvedValue(new Response(JSON.stringify(candidate), { status: 201 }))
  const client = createApiClient('http://127.0.0.1:8765', fetcher)
  await expect(client.generateCandidate('chapter-1', '推进未知威胁')).resolves.toEqual(candidate)
  expect(fetcher).toHaveBeenCalledWith(
    'http://127.0.0.1:8765/api/chapters/chapter-1/candidates',
    expect.objectContaining({ method: 'POST' }),
  )
})
```

- [ ] **Step 2: Run the client test and verify RED**

Run: `pnpm --filter desktop test --run`

Expected: test fails because `createApiClient` is missing.

- [ ] **Step 3: Implement the client and replace fixture state**

Use `VITE_API_URL`, defaulting to `http://127.0.0.1:8765`. On launch, list persisted projects. New Book calls `POST /api/projects`. Workspace loads the selected project, autosaves chapter text after a short debounce, generates a pending candidate without changing Canon, and exposes a separate “采纳为正文” action.

- [ ] **Step 4: Run frontend tests, build, and lint**

Run: `pnpm --filter desktop test --run && pnpm build && pnpm lint`

Expected: all commands exit `0`.

- [ ] **Step 5: Commit**

```bash
git add apps/desktop package.json pnpm-lock.yaml
git commit -m "Connect workspace to local creation API"
```

### Task 5: End-to-end evidence and operator docs

**Files:**
- Create: `apps/api/.env.example`
- Modify: `README.md`
- Modify: `package.json`
- Create: `scripts/dev.ps1`

- [ ] **Step 1: Add a smoke test for restart persistence**

The smoke test creates a project, generates and accepts a candidate, creates a fresh application instance against the same temporary SQLite path, and asserts the committed revision remains available.

- [ ] **Step 2: Verify the smoke test fails before restart wiring**

Run: `python -m pytest apps/api/tests/test_api.py -k restart -q`

Expected: the committed project is not loaded by the fresh app instance.

- [ ] **Step 3: Add unified development startup and documentation**

`scripts/dev.ps1` starts the API on `127.0.0.1:8765` and the desktop web shell on `127.0.0.1:5173`, both hidden, and prints their URLs and process IDs. README documents local data location, provider isolation, and the exact development commands.

- [ ] **Step 4: Run final verification**

```text
python -m pytest apps/api/tests -q
pnpm --filter desktop test --run
pnpm build
pnpm lint
```

Then exercise in a real browser:

```text
create novel → reload → open chapter → generate candidate
→ verify Canon unchanged → accept → reload → verify revision and text persist
```

- [ ] **Step 5: Commit**

```bash
git add README.md package.json scripts apps/api
git commit -m "Document and verify local creation loop"
```
