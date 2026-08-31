# Book-name Acquisition Orchestration Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add a tested `book name -> candidates -> selection -> Spirit acquisition -> Canonical and human exports -> absolute saved paths` product flow over the accepted v0.3 Novel Acquisition Core.

**Architecture:** Preserve v0.3 as the immutable accepted baseline and add `acceptance/novel-acquisition-v0.4-product-delta` as a thin overlay. Local code owns candidate resolution and orchestration; all multi-site search, site parsing, download, retry, login, TXT/EPUB/HTML resource export remain wrapped Spirit capabilities.

**Tech Stack:** Python 3.12, stdlib `argparse`/`dataclasses`/`json`/`subprocess`, Novel Acquisition Core, `spiritLHLS/novel-downloader`, `unittest`, GitHub Actions.

---

### Task 1: Deterministic candidate resolution

**Files:**
- Create: `acceptance/novel-acquisition-v0.4-product-delta/src/novel_acquisition/resolution.py`
- Create: `acceptance/novel-acquisition-v0.4-product-delta/tests/test_resolution.py`

- [ ] **Step 1: Write failing resolver tests**

Cover these exact behaviors with dictionary candidates matching `DiscoveryResult.to_dict()`:

```python
def test_exact_title_and_author_auto_selects_unique_candidate():
    result = resolve_candidates(CANDIDATES, title="刀剑神皇", author="乱世狂刀")
    assert result.status == "selected"
    assert result.selected["candidate_id"] == "site-a:42"

def test_same_work_on_multiple_sources_is_ambiguous_without_source():
    result = resolve_candidates(SAME_WORK_SOURCES, title="刀剑神皇", author="乱世狂刀")
    assert result.status == "ambiguous"

def test_explicit_candidate_must_be_present_in_discovery_results():
    with self.assertRaisesRegex(ValueError, "not present"):
        resolve_candidates(CANDIDATES, title="刀剑神皇", candidate_id="missing:1")
```

- [ ] **Step 2: Run the focused tests and verify RED**

Run from the assembled Core root:

```powershell
$env:PYTHONPATH='src'
python -m unittest tests.test_resolution -v
```

Expected: import failure for `novel_acquisition.resolution`.

- [ ] **Step 3: Implement the owned resolver contract**

Implement:

```python
@dataclass(frozen=True)
class CandidateResolution:
    status: Literal["selected", "ambiguous", "not_found"]
    candidates: list[dict[str, Any]]
    selected: dict[str, Any] | None
    reason: str

def candidate_id(candidate: Mapping[str, Any]) -> str:
    return f"{candidate['site']}:{candidate['book_id']}"

def resolve_candidates(
    candidates: Sequence[Mapping[str, Any]],
    *,
    title: str,
    author: str = "",
    site: str = "",
    candidate_id_value: str = "",
) -> CandidateResolution:
    copied = [dict(candidate) for candidate in candidates]
    return CandidateResolution("not_found", copied, None, "implementation starts after RED")
```

Normalize with Unicode NFKC, case-folding, and whitespace/punctuation removal. Attach `candidate_id`, `match_score`, and `match_reasons` to copied result dictionaries. Never mutate discovery results. Explicit candidate ID wins only if it exists in the returned set. Automatic selection requires exact title and a unique remaining source after author/site constraints.

- [ ] **Step 4: Run focused and existing discovery tests and verify GREEN**

```powershell
python -m unittest tests.test_resolution tests.test_discovery -v
```

Expected: all tests pass.

- [ ] **Step 5: Commit the resolver slice**

```powershell
git add acceptance/novel-acquisition-v0.4-product-delta
git commit -m "feat: resolve book discovery candidates"
```

### Task 2: Spirit native resource export in the existing acquisition run

**Files:**
- Create: `acceptance/novel-acquisition-v0.4-product-delta/src/novel_acquisition/adapters/spirit_runner.py` as the v0.3-compatible override of the accepted runner
- Create: `acceptance/novel-acquisition-v0.4-product-delta/src/novel_acquisition/adapters/spirit.py` as the v0.3-compatible override of the accepted adapter
- Create: `acceptance/novel-acquisition-v0.4-product-delta/tests/test_spirit_exports.py`

- [ ] **Step 1: Write failing tests for exporter delegation and metadata**

Use a temporary fake `novel_downloader` package injected through `PYTHONPATH`. Its client records `download_book()` and `export_book()` calls and creates `.txt`, `.epub`, and `.html` files. Assert:

```python
self.assertEqual(recorded_formats, ["txt", "epub", "html"])
self.assertTrue(all(Path(path).is_absolute() for path in manifest["exports"]))
self.assertEqual(adapter_book.metadata["upstream_exports"]["epub"][0], expected_epub)
```

- [ ] **Step 2: Run focused test and verify RED**

```powershell
python -m unittest tests.test_spirit_exports -v
```

Expected: runner rejects `--export-format` / adapter lacks export metadata.

- [ ] **Step 3: Extend the runner only as a Spirit wrapper**

Add repeatable `--export-format` and optional `--export-dir`. After the existing `download_book()` succeeds, call:

```python
from novel_downloader.schemas import ExporterConfig

exported = client.export_book(
    book,
    cfg=ExporterConfig(append_timestamp=False),
    formats=args.export_format,
)
```

Configure `ClientConfig.output_dir` to the persistent absolute export directory. Serialize returned paths in `spirit-run.json` under:

```json
{"exports": {"txt": ["C:/output/book.txt"], "epub": ["C:/output/book.epub"], "html": ["C:/output/book.html"]}}
```

Do not add any exporter implementation.

- [ ] **Step 4: Extend the adapter without changing Canonical types**

Add optional constructor fields `export_formats: Sequence[str]` and `export_output_dir: Path | None`; pass them to the runner. Parse `spirit-run.json` inside `load_spirit_cache()` and add validated, absolute existing paths to `AdapterBook.metadata["upstream_exports"]`. Preserve the run manifest as a raw asset.

- [ ] **Step 5: Run Spirit adapter/runner/export tests and verify GREEN**

```powershell
python -m unittest tests.test_spirit_runner tests.test_spirit_adapter tests.test_spirit_exports -v
```

Expected: all tests pass and the fake confirms native exporter delegation.

- [ ] **Step 6: Commit the Spirit wrapper slice**

```powershell
git add acceptance/novel-acquisition-v0.4-product-delta
git commit -m "feat: preserve Spirit resource exports"
```

### Task 3: Book-name orchestration service

**Files:**
- Create: `acceptance/novel-acquisition-v0.4-product-delta/src/novel_acquisition/orchestration.py`
- Create: `acceptance/novel-acquisition-v0.4-product-delta/tests/test_bookname_orchestration.py`

- [ ] **Step 1: Write a failing full-flow deterministic test**

Inject a fake discovery provider returning two real-shaped candidates and a deterministic `AcquisitionAdapter` returning two `RawChapter` values. The test must use a real `BookStore` and assert:

```python
result = service.get(
    "测试长篇",
    author="测试作者",
    candidate_id_value="demo-a:book-42",
    output_root=tmp_path,
    formats=["md", "txt"],
)
self.assertEqual(result.status, "completed")
self.assertEqual(result.selected_candidate["acquisition_locator"], "spirit://demo-a/book-42")
self.assertTrue(Path(result.manifest_path).is_file())
self.assertTrue(Path(result.canonical_exports["md"]).is_file())
self.assertTrue(Path(result.canonical_exports["txt"]).is_file())
```

- [ ] **Step 2: Run focused test and verify RED**

```powershell
python -m unittest tests.test_bookname_orchestration -v
```

Expected: import failure for `novel_acquisition.orchestration`.

- [ ] **Step 3: Implement orchestration and result contracts**

Implement frozen result/event dataclasses and `BookNameAcquisitionService.get()` with dependency injection for `DiscoveryService` and acquisition-service factory. Stages are `discovering`, `awaiting_selection`, `acquiring`, `exporting`, `completed`, and `failed`. Preserve discovery payload and selected candidate on every post-discovery failure.

For production acquisition instantiate `SpiritNovelDownloaderAdapter` with requested human formats and the persistent `<output>/resources` directory, followed by the existing local/cache/web adapters in their accepted order. Read Canonical `exports/full.md` and `exports/full.txt` from the manifest directory; label Spirit paths separately.

- [ ] **Step 4: Run orchestration and full deterministic regression**

```powershell
python -m unittest discover -s tests -v
```

Expected: all v0.2.2, v0.3, and v0.4 tests pass.

- [ ] **Step 5: Commit the orchestration slice**

```powershell
git add acceptance/novel-acquisition-v0.4-product-delta
git commit -m "feat: orchestrate acquisition by book name"
```

### Task 4: CLI product experience and error reporting

**Files:**
- Create: `acceptance/novel-acquisition-v0.4-product-delta/src/novel_acquisition/cli.py` as the v0.3-compatible override
- Create: `acceptance/novel-acquisition-v0.4-product-delta/tests/test_get_cli.py`
- Create: `acceptance/novel-acquisition-v0.4-product-delta/README.md`

- [ ] **Step 1: Write failing CLI tests**

Cover:

```python
main(["get", "刀剑神皇", "--author", "乱世狂刀", "--json"])
main(["get", "同名书", "--json"])
main(["get", "同名书", "--candidate", "site-b:9", "--format", "epub", "html"])
```

Assert exit codes `0` completed, `3` ambiguous, `1` failed; stdout is valid JSON under `--json`; progress/errors go to stderr; completed payload contains absolute `manifest_path` and resource paths.

- [ ] **Step 2: Run focused test and verify RED**

```powershell
python -m unittest tests.test_get_cli -v
```

Expected: parser rejects `get`.

- [ ] **Step 3: Add `get` without changing existing commands**

Add arguments from the design. Convert comma-free repeated/nargs formats to the supported set `md`, `txt`, `epub`, `html`. Print a compact candidate list on ambiguity and an exact “保存位置” block on success. `--json` emits only the structured result to stdout.

- [ ] **Step 4: Run CLI and full deterministic regression**

```powershell
python -m unittest tests.test_get_cli -v
python -m unittest discover -s tests -v
```

Expected: all tests pass with no warnings or tracebacks.

- [ ] **Step 5: Commit the CLI slice**

```powershell
git add acceptance/novel-acquisition-v0.4-product-delta
git commit -m "feat: add book-name get command"
```

### Task 5: Assembly, CI, and real-source evidence

**Files:**
- Modify: `.github/workflows/novel-acquisition-live-acceptance.yml`
- Create: `acceptance/BOOKNAME_ACQUISITION_PRODUCT_ACCEPTANCE.md`

- [ ] **Step 1: Update assembly to overlay v0.4 after v0.3**

Add:

```bash
cp -R acceptance/novel-acquisition-v0.4-product-delta/. "$CORE_ROOT"/
```

Keep the accepted v0.3 discovery and two-site regression steps.

- [ ] **Step 2: Add deterministic product-flow CI**

Run the full assembled test suite before installing Spirit, proving the optional dependency failure remains explicit and the fake vertical slice works.

- [ ] **Step 3: Add bounded live product E2E**

Use a public/authorized searchable work and explicit returned `site:book_id`, then run `novel-acquire get` with `--max-chapters 2`, canonical `md/txt`, and Spirit-supported human formats. Verify:

```python
assert result["status"] == "completed"
assert Path(result["manifest_path"]).is_file()
assert all(Path(path).is_file() for path in flattened_resource_paths)
assert len(manifest["chapters"]) == 2
```

If a requested format is unsupported for the chosen site, report that format separately and use a site/format combination proven by Spirit rather than implementing a fallback exporter.

- [ ] **Step 4: Run fresh local verification**

Assemble into a clean temporary directory, install it into an isolated virtual environment, run the entire deterministic suite, then run the bounded live flow. Record exact commands, exit codes, selected candidate, site/book ID, manifest, resource paths, and any source-specific failure.

- [ ] **Step 5: Update acceptance evidence and commit**

Document local/CI/live states separately in `acceptance/BOOKNAME_ACQUISITION_PRODUCT_ACCEPTANCE.md` and commit only after fresh evidence:

```powershell
git add .github/workflows/novel-acquisition-live-acceptance.yml acceptance
git commit -m "ci: verify book-name acquisition product flow"
```

- [ ] **Step 6: Push the acceptance branch and inspect CI**

```powershell
git push origin novel-acquisition-live-acceptance
gh run list --repo Kvxw1105/AI-Novel-Workbench --branch novel-acquisition-live-acceptance --limit 5
```

Wait for the triggered run, download the artifact, and verify its JSON/manifests before reporting CI or live E2E success.
