from __future__ import annotations

import json
import os
import time
from contextlib import asynccontextmanager
from dataclasses import asdict
from pathlib import Path
from typing import Any, AsyncIterator

from fastapi import FastAPI, HTTPException, Query, Request, Response, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, StreamingResponse

from . import adapters
from .backup import BackupService
from .backup_api import create_backup_router
from .director_driver import DirectorDriver
from .director_run_service import DirectorRunService, DirectorRunStateError
from .director_service import (
    DirectorBudgetExceededError,
    DirectorService,
    DirectorStepResult,
)
from .evaluation import metrics_to_dict
from .models import AppliedState, CandidateContext
from .ops_api import create_ops_router
from .repository import (
    NovelRepository,
    RepositoryNotFoundError,
    StaleCandidateStatusError,
    StaleRevisionError,
)
from .schemas import (
    BlueprintCreate,
    CandidateBatchCreate,
    CandidateCreate,
    ChapterUpdate,
    DirectorRunCreate,
    DirectorStepCreate,
    ProjectCreate,
)
from .service import (
    BatchModelRequestError,
    BlueprintService,
    BlueprintValidationError,
    CreationService,
    StaleBlueprintCandidateError,
    StaleCandidateError,
)
from .state_service import (
    StaleStateCandidateError,
    StateCandidateStateError,
    StateService,
)


def _not_found(resource: str, resource_id: str) -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_404_NOT_FOUND,
        detail={
            "code": "not_found",
            "resource": resource,
            "resource_id": resource_id,
        },
    )


def _stale_revision(error: StaleRevisionError) -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_409_CONFLICT,
        detail={
            "code": "stale_revision",
            "expected_revision": error.expected_revision,
            "actual_revision": error.actual_revision,
        },
    )


def _stale_blueprint_candidate(error: StaleBlueprintCandidateError) -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_409_CONFLICT,
        detail={
            "code": "blueprint_candidate_not_pending",
            "candidate_id": error.candidate_id,
            "status": error.status,
        },
    )


def _stale_state_candidate(error: StateCandidateStateError) -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_409_CONFLICT,
        detail={
            "code": "state_candidate_not_pending",
            "candidate_id": error.candidate_id,
            "status": error.status,
        },
    )


def _stale_state_canon(error: StaleStateCandidateError) -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_409_CONFLICT,
        detail={
            "code": "state_candidate_stale",
            "candidate_id": error.candidate_id,
        },
    )


def _applied_state_payload(
    state_service: StateService, applied: AppliedState
) -> dict[str, Any]:
    """Serialize an applied state with a computed ``stale`` flag.

    ``stale`` mirrors the service's staleness check against the stored
    canonical fingerprint: true when any chapter the state inherits from has
    moved since it was applied (or when the row predates fingerprinting).
    """
    return {**asdict(applied), "stale": state_service.applied_state_is_stale(applied)}


# starlette renamed the 422 constant to HTTP_422_UNPROCESSABLE_CONTENT in
# newer releases, while older starlette only ships HTTP_422_UNPROCESSABLE_ENTITY.
# A plain int keeps the schema-error status stable across both dependency
# ranges instead of depending on which starlette version is installed.
_HTTP_422_UNPROCESSABLE_CONTENT = 422

# Origins allowed for cross-origin writes. Both the CSRF guard below and the
# CORS middleware share this list, so they can never drift apart.
_ALLOWED_DEV_ORIGINS = frozenset(
    {
        "http://127.0.0.1:5173",
        "http://localhost:5173",
        "http://127.0.0.1:4174",
        "http://localhost:4174",
    }
)

# Methods with side effects; a cross-site simple request (no custom header)
# must not be able to reach them from a foreign origin.
_MUTATING_METHODS = frozenset({"POST", "PATCH", "PUT", "DELETE"})

# Custom intent header sent by the desktop client. A browser page cannot add
# this header cross-origin without first passing the CORS preflight, which is
# already restricted to _ALLOWED_DEV_ORIGINS — so its presence is a trusted
# signal. It keeps the API friendly to non-browser callers (curl, tests,
# desktop backends) that send no Origin at all.
_INTENT_HEADER = "x-requested-with"


def _context_payload(context: CandidateContext) -> dict[str, Any]:
    """Serialize a candidate context, exposing run_id as batch_id."""
    return {
        "batch_id": context.run_id,
        "batch_fingerprint": context.batch_fingerprint,
        "index_in_batch": context.index_in_batch,
        "requested_count": context.requested_count,
        "provider_name": context.provider_name,
        "calls_made": context.calls_made,
        "instruction": context.instruction,
        "created_at": context.created_at,
    }


def _director_step_payload(
    state_service: StateService, result: DirectorStepResult
) -> dict[str, Any]:
    """Serialize a director-step outcome with audit evidence for every
    candidate: identity, batch position, persisted metrics, and the verdict
    that drove the acceptance decision."""
    return {
        "status": result.status,
        "reason": {"code": result.reason_code, "detail": result.reason_detail},
        "chapter_id": result.chapter_id,
        "mode": result.mode,
        "batch_id": result.batch_id,
        "source_revision": result.source_revision,
        "requested_count": result.requested_count,
        "calls_made": result.calls_made,
        "provider_name": result.provider_name,
        "min_overall_score": result.min_overall_score,
        "max_provider_calls": result.max_provider_calls,
        "reject_on_warn": result.reject_on_warn,
        "selected_candidate_id": result.selected_candidate_id,
        "candidate_evidence": [
            {
                "candidate": asdict(verdict.candidate),
                "index_in_batch": verdict.index_in_batch,
                "metrics": verdict.metrics_payload,
                "overall_score": verdict.overall_score,
                "dimension_statuses": verdict.dimension_statuses,
                "fail_dimensions": list(verdict.fail_dimensions),
                "warn_dimensions": list(verdict.warn_dimensions),
                "rejection_codes": list(verdict.rejection_codes),
                "eligible": verdict.eligible,
            }
            for verdict in result.candidates
        ],
        "accept": asdict(result.accept) if result.accept is not None else None,
        "state": (
            _applied_state_payload(state_service, result.applied_state)
            if result.applied_state is not None
            else None
        ),
    }


def create_app(
    database_path: str | Path | None = None,
    *,
    enable_director_driver: bool = False,
) -> FastAPI:
    resolved_path = Path(
        database_path
        or os.environ.get("NOVEL_WORKBENCH_DB", "data/workbench.db")
    )
    repository = NovelRepository(resolved_path)
    model_adapter = adapters.build_model_adapter()
    state_service = StateService(repository)
    service = CreationService(repository, model_adapter, state_service=state_service)
    blueprint_service = BlueprintService(repository, model_adapter)
    director_service = DirectorService(
        creation_service=service, state_service=state_service
    )
    director_run_service = DirectorRunService(repository, director_service)
    director_driver = DirectorDriver(
        repository=repository,
        creation_service=service,
        state_service=state_service,
        run_service=director_run_service,
        director_service=director_service,
    )
    @asynccontextmanager
    async def _lifespan(_app: FastAPI) -> AsyncIterator[None]:
        """Arm the in-process driver (and recover runs left running by a
        previous process) when the application explicitly enabled it. The
        legacy advance endpoint stays untouched for non-driver callers."""
        if enable_director_driver:
            director_driver.start()
        yield

    app = FastAPI(
        title="AI Novel Workbench Local API",
        version="0.1.0",
        lifespan=_lifespan,
    )
    app.state.repository = repository
    app.state.creation_service = service
    app.state.blueprint_service = blueprint_service
    app.state.state_service = state_service
    app.state.director_service = director_service
    app.state.director_run_service = director_run_service
    app.state.director_driver = director_driver
    director_run_service.set_driver_active(director_driver.is_active)
    backup_service = BackupService(repository.database)
    app.include_router(create_ops_router(resolved_path, model_adapter))
    app.include_router(create_backup_router(backup_service))
    app.add_middleware(
        CORSMiddleware,
        allow_origins=sorted(_ALLOWED_DEV_ORIGINS),
        allow_credentials=False,
        allow_methods=["GET", "POST", "PATCH", "OPTIONS"],
        # X-Requested-With must be preflight-allowable or the browser would
        # reject the desktop client's intent header before it is ever sent.
        allow_headers=["Content-Type", "X-Requested-With"],
    )

    @app.middleware("http")
    async def guard_mutating_requests(request: Request, call_next: Any) -> Response:
        """Block cross-origin writes from unapproved origins.

        A mutating request (POST/PATCH/PUT/DELETE under /api) is rejected with
        403 *before* the endpoint runs — so a rejected request can never write
        — unless one of these holds:

        * no ``Origin`` header at all (curl, TestClient, desktop tooling), or
        * the ``Origin`` is one of the allowed local dev origins, or
        * the request carries the desktop client's intent header
          (``X-Requested-With``), which foreign browser pages cannot forge
          without passing the CORS preflight first.

        The error body stays generic: nothing about the request (origin, key
        material, upstream detail) is echoed back.
        """
        if (
            request.method in _MUTATING_METHODS
            and request.url.path.startswith("/api/")
        ):
            origin = request.headers.get("origin")
            if origin:
                allowed = origin in _ALLOWED_DEV_ORIGINS
                has_intent = request.headers.get(_INTENT_HEADER) is not None
                if not allowed and not has_intent:
                    return JSONResponse(
                        status_code=status.HTTP_403_FORBIDDEN,
                        content={
                            "detail": {
                                "code": "origin_not_allowed",
                                "message": "跨源写入被拒绝：请求来源未被允许。",
                            }
                        },
                    )
        return await call_next(request)

    @app.get("/api/health")
    def health() -> dict[str, str]:
        return {
            "status": "ok",
            "storage": "sqlite",
            "model_provider": model_adapter.provider_name,
        }

    @app.get("/api/projects")
    def list_projects() -> list[dict[str, Any]]:
        return [asdict(project) for project in repository.list_projects()]

    @app.post("/api/projects", status_code=status.HTTP_201_CREATED)
    def create_project(payload: ProjectCreate) -> dict[str, Any]:
        project = repository.create_project(
            title=payload.title.strip(),
            premise=payload.premise.strip(),
            genre=payload.genre.strip(),
        )
        return asdict(project)

    @app.get("/api/projects/{project_id}")
    def get_project(project_id: str) -> dict[str, Any]:
        project = repository.get_project(project_id)
        if project is None:
            raise _not_found("project", project_id)
        return asdict(project)

    @app.get("/api/projects/{project_id}/state")
    def get_project_state(project_id: str) -> dict[str, Any]:
        if repository.get_project(project_id) is None:
            raise _not_found("project", project_id)
        snapshot = repository.get_latest_state(project_id)
        if snapshot is None:
            raise _not_found("narrative_state", project_id)
        return asdict(snapshot)

    @app.post(
        "/api/projects/{project_id}/director-runs",
        status_code=status.HTTP_201_CREATED,
    )
    def create_director_run(
        project_id: str, payload: DirectorRunCreate
    ) -> dict[str, Any]:
        try:
            run = director_run_service.create_run(
                project_id=project_id,
                chapter_count=payload.chapter_count,
                instruction=payload.instruction.strip(),
                mode=payload.mode,
                candidate_count=payload.candidate_count,
                min_overall_score=payload.min_overall_score,
                max_provider_calls_per_chapter=payload.max_provider_calls_per_chapter,
                reject_on_warn=payload.reject_on_warn,
            )
        except RepositoryNotFoundError:
            raise _not_found("project", project_id) from None
        # The backend drives the run from here on; the client only observes.
        # Spawning runs only when the driver is enabled keeps the legacy
        # step-per-call flow (advance) unclaimed on the same run.
        if enable_director_driver:
            director_driver.spawn(run["id"])
        return run

    @app.get("/api/projects/{project_id}/director-runs/active")
    def get_active_director_run(project_id: str) -> dict[str, Any]:
        """Discover the newest non-terminal run of a project.

        Powers the frontend's recovery path: after a page refresh or an API
        restart the client asks this endpoint whether a run is still live
        (running / paused / advancing) and, if so, re-attaches to it —
        driving it again or offering resume. Yields ``{"run": null}`` when
        nothing is in flight.
        """
        try:
            return {"run": director_run_service.active_run(project_id)}
        except RepositoryNotFoundError:
            raise _not_found("project", project_id) from None

    @app.get("/api/director-runs/{run_id}")
    def get_director_run(run_id: str) -> dict[str, Any]:
        try:
            return director_run_service.get_run(run_id)
        except RepositoryNotFoundError:
            raise _not_found("director_run", run_id) from None

    _TERMINAL_RUN_STATUSES = frozenset({"completed", "cancelled", "failed"})

    @app.get("/api/director-runs/{run_id}/events")
    def director_run_events(
        run_id: str,
        after: int = Query(default=0, ge=0),
        tail: bool = Query(default=True),
    ) -> StreamingResponse:
        """Cursor-based run event stream (SSE).

        The client passes ``after`` = its last seen sequence; the stream first
        replays every persisted event with ``sequence > after`` (catch-up
        after a disconnect or refresh), then — unless ``tail=false`` — keeps
        live-tailing the ledger until the client disconnects. Sequences are
        per-run and monotonic, so replay and tail can never duplicate or skip
        an event. Terminal runs flush their full ledger and then end the
        stream either way; ``tail=false`` returns exactly the replay window
        (a plain ledger query) and ends immediately.
        """
        try:
            director_run_service.get_run(run_id)
        except RepositoryNotFoundError:
            raise _not_found("director_run", run_id) from None

        def event_stream() -> Any:
            last = max(after, 0)
            while True:
                events = director_run_service.events.list_after(
                    run_id, after_sequence=last, limit=500
                )
                for event in events:
                    yield f"data: {json.dumps(event, ensure_ascii=False)}\n\n"
                    last = event["sequence"]
                if not tail:
                    return
                run = director_run_service.get_run(run_id)
                if run["status"] in _TERMINAL_RUN_STATUSES and not events:
                    break
                time.sleep(0.25)

        return StreamingResponse(
            event_stream(),
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-cache",
                "X-Accel-Buffering": "no",
            },
        )

    def _run_state_conflict(error: DirectorRunStateError) -> HTTPException:
        return HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "director_run_not_running",
                "run_id": error.run_id,
                "status": error.status,
            },
        )

    def _maybe_continue_manual_run(
        candidate_id: str,
        *,
        accepted: bool,
        accept_result: Any = None,
    ) -> None:
        """After the author decided on a candidate, release any manual run
        parked on it and re-arm the backend driver.

        Acceptance: the candidate was committed (single atomic accept), the
        run ledger gains committed/state_updated and continues to the next
        chapter or completes. Rejection: the run regenerates the same chapter.
        Candidates that do not belong to a run are ignored.
        """
        run = director_run_service.on_candidate_decision(
            candidate_id, accepted=accepted, accept_result=accept_result
        )
        if (
            run is not None
            and run["status"] == "running"
            and enable_director_driver
        ):
            director_driver.spawn(run["id"])

    @app.post("/api/director-runs/{run_id}/advance")
    def advance_director_run(run_id: str) -> dict[str, Any]:
        try:
            run, result = director_run_service.advance(run_id)
        except RepositoryNotFoundError:
            raise _not_found("director_run", run_id) from None
        except DirectorRunStateError as error:
            raise _run_state_conflict(error) from error
        except DirectorBudgetExceededError:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail={"code": "budget_exceeded", "message": "模型调用预算不足。"},
            ) from None
        except adapters.ModelConfigurationError:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail={
                    "code": "model_configuration",
                    "message": "真实模型供应商配置缺失或无效。",
                },
            ) from None
        except (BatchModelRequestError, adapters.ModelRequestError):
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail={
                    "code": "model_unavailable",
                    "message": "模型供应商请求失败，请稍后重试或检查配置。",
                },
            ) from None
        except StaleCandidateError as error:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail={
                    "code": "stale_candidate",
                    "candidate_revision": error.candidate_revision,
                    "chapter_revision": error.chapter_revision,
                },
            ) from error
        return {"run": run, "step": _director_step_payload(state_service, result)}

    @app.post("/api/director-runs/{run_id}/pause")
    def pause_director_run(run_id: str) -> dict[str, Any]:
        try:
            return director_run_service.pause(run_id)
        except RepositoryNotFoundError:
            raise _not_found("director_run", run_id) from None
        except DirectorRunStateError as error:
            raise _run_state_conflict(error) from error

    @app.post("/api/director-runs/{run_id}/resume")
    def resume_director_run(run_id: str) -> dict[str, Any]:
        try:
            run = director_run_service.resume(run_id)
        except RepositoryNotFoundError:
            raise _not_found("director_run", run_id) from None
        except DirectorRunStateError as error:
            raise _run_state_conflict(error) from error
        # Re-arm the backend driver for the resumed run.
        if enable_director_driver:
            director_driver.spawn(run_id)
        return run

    @app.post("/api/director-runs/{run_id}/cancel")
    def cancel_director_run(run_id: str) -> dict[str, Any]:
        try:
            return director_run_service.cancel(run_id)
        except RepositoryNotFoundError:
            raise _not_found("director_run", run_id) from None
        except DirectorRunStateError as error:
            raise _run_state_conflict(error) from error

    @app.post(
        "/api/projects/{project_id}/chapters",
        status_code=status.HTTP_201_CREATED,
    )
    def create_chapter(project_id: str) -> dict[str, Any]:
        try:
            chapter = repository.create_chapter(project_id)
        except RepositoryNotFoundError:
            raise _not_found("project", project_id) from None
        return asdict(chapter)

    @app.patch("/api/chapters/{chapter_id}")
    def update_chapter(chapter_id: str, payload: ChapterUpdate) -> dict[str, Any]:
        try:
            chapter = repository.update_chapter(
                chapter_id,
                title=payload.title.strip(),
                canon_text=payload.canon_text,
                expected_revision=payload.expected_revision,
            )
        except RepositoryNotFoundError:
            raise _not_found("chapter", chapter_id) from None
        except StaleRevisionError as error:
            raise _stale_revision(error) from error
        return asdict(chapter)

    @app.post(
        "/api/chapters/{chapter_id}/candidates",
        status_code=status.HTTP_201_CREATED,
    )
    def generate_candidate(
        chapter_id: str, payload: CandidateCreate
    ) -> dict[str, Any]:
        try:
            candidate = service.generate_candidate(
                chapter_id, payload.instruction.strip()
            )
        except RepositoryNotFoundError:
            raise _not_found("chapter", chapter_id) from None
        except adapters.ModelConfigurationError:
            # Provider config missing/invalid at request time. Keep the body
            # generic: never expose upstream detail or the API key.
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail={
                    "code": "model_configuration",
                    "message": "真实模型供应商配置缺失或无效。",
                },
            ) from None
        except adapters.ModelRequestError:
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail={
                    "code": "model_unavailable",
                    "message": "模型供应商请求失败，请稍后重试或检查配置。",
                },
            ) from None
        return asdict(candidate)

    @app.post("/api/chapters/{chapter_id}/candidates/stream")
    def stream_candidate(
        chapter_id: str, payload: CandidateCreate
    ) -> StreamingResponse:
        """Stream a single candidate as server-sent events.

        Events are ``data: <json>`` lines: ``{"event": "token", "text": ...}``
        while generating, then exactly one terminal event — either
        ``{"event": "done", "candidate": {...}}`` (the candidate is persisted
        only now, via the same path as the non-streaming endpoint, so
        Candidate → Canon semantics are identical) or
        ``{"event": "error", ...}``. The chapter must exist; a missing
        chapter is a plain 404 before any streaming starts. Aborting the
        request mid-stream leaves Canon and the candidate table untouched.
        """
        try:
            repository.get_chapter(chapter_id)
        except RepositoryNotFoundError:
            raise _not_found("chapter", chapter_id) from None

        def event_stream() -> Any:
            for event in service.stream_candidate(
                chapter_id, payload.instruction.strip()
            ):
                yield f"data: {json.dumps(event, ensure_ascii=False)}\n\n"

        return StreamingResponse(
            event_stream(),
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-cache",
                "X-Accel-Buffering": "no",
            },
        )

    @app.post("/api/candidates/{candidate_id}/accept")
    def accept_candidate(candidate_id: str) -> dict[str, Any]:
        try:
            result = service.accept_candidate(candidate_id)
        except RepositoryNotFoundError:
            raise _not_found("candidate", candidate_id) from None
        except StaleCandidateError as error:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail={
                    "code": "stale_candidate",
                    "candidate_revision": error.candidate_revision,
                    "chapter_revision": error.chapter_revision,
                },
            ) from error
        _maybe_continue_manual_run(candidate_id, accepted=True, accept_result=result)
        return asdict(result)

    @app.post("/api/chapters/{chapter_id}/candidates/batch")
    def generate_candidates_batch(
        chapter_id: str, payload: CandidateBatchCreate
    ) -> dict[str, Any]:
        try:
            result = service.generate_candidates_batch(
                chapter_id, payload.instruction.strip(), payload.count
            )
        except RepositoryNotFoundError:
            raise _not_found("chapter", chapter_id) from None
        except adapters.ModelConfigurationError:
            # Provider config missing/invalid at request time. Keep the body
            # generic: never expose upstream detail or the API key.
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail={
                    "code": "model_configuration",
                    "message": "真实模型供应商配置缺失或无效。",
                },
            ) from None
        except BatchModelRequestError as error:
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail={
                    "code": "model_unavailable",
                    "message": "模型供应商请求失败，请稍后重试或检查配置。",
                    "calls_attempted": error.calls_attempted,
                    "requested_count": payload.count,
                },
            ) from error
        except adapters.ModelRequestError:
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail={
                    "code": "model_unavailable",
                    "message": "模型供应商请求失败，请稍后重试或检查配置。",
                },
            ) from None
        return {
            "chapter_id": result.chapter.id,
            "batch_id": result.batch_id,
            "source_revision": result.source_revision,
            "requested_count": result.requested_count,
            "calls_made": result.calls_made,
            "provider_name": result.provider_name,
            "batch_fingerprint": result.batch_fingerprint,
            "warnings": list(result.warnings),
            "candidates": [
                {
                    **asdict(candidate),
                    "index_in_batch": context.index_in_batch,
                    "metrics": metrics_to_dict(metrics) if metrics is not None else None,
                }
                for candidate, context, metrics in result.candidates
            ],
        }

    @app.post("/api/chapters/{chapter_id}/director-step")
    def director_step(chapter_id: str, payload: DirectorStepCreate) -> dict[str, Any]:
        """Run one automatic-director step for a chapter.

        The step generates a candidate batch within the model-call budget,
        accepts exactly the best eligible candidate (ties by batch order), and
        auto-applies the state candidate returned by that single accept.
        Failure/safety mapping mirrors the other model-backed endpoints: no
        upstream detail or key material ever reaches the response body.
        """
        try:
            result = director_service.run_step(
                chapter_id=chapter_id,
                instruction=payload.instruction.strip(),
                mode=payload.mode,
                candidate_count=payload.candidate_count,
                min_overall_score=payload.min_overall_score,
                max_provider_calls=payload.max_provider_calls,
                reject_on_warn=payload.reject_on_warn,
            )
        except DirectorBudgetExceededError:
            # Cross-field budget guard: candidate_count > max_provider_calls.
            # Rejected before any provider call; no upstream detail echoed.
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail={
                    "code": "budget_exceeded",
                    "candidate_count": payload.candidate_count,
                    "max_provider_calls": payload.max_provider_calls,
                    "message": "候选数量超出模型调用预算，未发起任何模型调用。",
                },
            ) from None
        except RepositoryNotFoundError:
            raise _not_found("chapter", chapter_id) from None
        except adapters.ModelConfigurationError:
            # Provider config missing/invalid at request time. Keep the body
            # generic: never expose upstream detail or the API key.
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail={
                    "code": "model_configuration",
                    "message": "真实模型供应商配置缺失或无效。",
                },
            ) from None
        except BatchModelRequestError as error:
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail={
                    "code": "model_unavailable",
                    "message": "模型供应商请求失败，请稍后重试或检查配置。",
                    "calls_attempted": error.calls_attempted,
                    "requested_count": payload.candidate_count,
                },
            ) from error
        except adapters.ModelRequestError:
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail={
                    "code": "model_unavailable",
                    "message": "模型供应商请求失败，请稍后重试或检查配置。",
                },
            ) from None
        except StaleCandidateError as error:
            # The accept raced a concurrent write: report the conflict without
            # exposing anything beyond the revisions.
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail={
                    "code": "stale_candidate",
                    "candidate_revision": error.candidate_revision,
                    "chapter_revision": error.chapter_revision,
                },
            ) from error
        return _director_step_payload(state_service, result)

    @app.get("/api/chapters/{chapter_id}/candidates")
    def list_chapter_candidates(chapter_id: str) -> list[dict[str, Any]]:
        try:
            repository.get_chapter(chapter_id)
        except RepositoryNotFoundError:
            raise _not_found("chapter", chapter_id) from None
        return [
            {
                "candidate": asdict(item.candidate),
                "context": _context_payload(item.context)
                if item.context is not None
                else None,
                "metrics": metrics_to_dict(item.metrics) if item.metrics is not None else None,
            }
            for item in repository.list_candidates(chapter_id)
        ]

    @app.post("/api/candidates/{candidate_id}/reject")
    def reject_candidate(candidate_id: str) -> dict[str, Any]:
        try:
            candidate = repository.reject_candidate(candidate_id)
        except RepositoryNotFoundError:
            raise _not_found("candidate", candidate_id) from None
        except StaleCandidateStatusError as error:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail={
                    "code": "candidate_not_pending",
                    "candidate_id": error.candidate_id,
                    "status": error.status,
                },
            ) from error
        _maybe_continue_manual_run(candidate_id, accepted=False)
        return asdict(candidate)

    @app.post(
        "/api/projects/{project_id}/blueprint-candidates",
        status_code=status.HTTP_201_CREATED,
    )
    def generate_blueprint_candidate(
        project_id: str, payload: BlueprintCreate
    ) -> dict[str, Any]:
        try:
            candidate = blueprint_service.generate_blueprint_candidate(
                project_id,
                source_text=payload.source_text,
                source_format=payload.source_format,
            )
        except RepositoryNotFoundError:
            raise _not_found("project", project_id) from None
        except BlueprintValidationError as error:
            # The adapter produced JSON the blueprint schema rejects. Keep the
            # validation detail (no upstream or key material can reach here).
            raise HTTPException(
                status_code=_HTTP_422_UNPROCESSABLE_CONTENT,
                detail={
                    "code": "invalid_blueprint",
                    "message": str(error),
                },
            ) from error
        except adapters.ModelConfigurationError:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail={
                    "code": "model_configuration",
                    "message": "真实模型供应商配置缺失或无效。",
                },
            ) from None
        except adapters.ModelRequestError:
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail={
                    "code": "model_unavailable",
                    "message": "模型供应商请求失败，请稍后重试或检查配置。",
                },
            ) from None
        return asdict(candidate)

    @app.get("/api/projects/{project_id}/blueprint-candidates")
    def list_blueprint_candidates(project_id: str) -> list[dict[str, Any]]:
        if repository.get_project(project_id) is None:
            raise _not_found("project", project_id)
        candidates = blueprint_service.list_blueprint_candidates(project_id)
        return [asdict(candidate) for candidate in candidates]

    @app.post("/api/blueprint-candidates/{blueprint_candidate_id}/accept")
    def accept_blueprint_candidate(blueprint_candidate_id: str) -> dict[str, Any]:
        try:
            result = blueprint_service.accept_blueprint_candidate(
                blueprint_candidate_id
            )
        except RepositoryNotFoundError:
            raise _not_found("blueprint_candidate", blueprint_candidate_id) from None
        except StaleBlueprintCandidateError as error:
            raise _stale_blueprint_candidate(error) from error
        return asdict(result)

    @app.post("/api/blueprint-candidates/{blueprint_candidate_id}/reject")
    def reject_blueprint_candidate(blueprint_candidate_id: str) -> dict[str, Any]:
        try:
            candidate = blueprint_service.reject_blueprint_candidate(
                blueprint_candidate_id
            )
        except RepositoryNotFoundError:
            raise _not_found("blueprint_candidate", blueprint_candidate_id) from None
        except StaleBlueprintCandidateError as error:
            raise _stale_blueprint_candidate(error) from error
        return asdict(candidate)

    @app.get("/api/projects/{project_id}/blueprint")
    def get_applied_blueprint(project_id: str) -> dict[str, Any]:
        blueprint = blueprint_service.get_applied_blueprint(project_id)
        if blueprint is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail={"code": "not_found", "resource": "blueprint"},
            )
        return asdict(blueprint)

    @app.post(
        "/api/chapters/{chapter_id}/state-candidates",
        status_code=status.HTTP_201_CREATED,
    )
    def generate_state_candidate(chapter_id: str) -> dict[str, Any]:
        try:
            candidate = state_service.generate_candidate_for_chapter(chapter_id)
        except RepositoryNotFoundError:
            raise _not_found("chapter", chapter_id) from None
        return asdict(candidate)

    @app.get("/api/projects/{project_id}/state-candidates")
    def list_state_candidates(project_id: str) -> list[dict[str, Any]]:
        if repository.get_project(project_id) is None:
            raise _not_found("project", project_id)
        candidates = state_service.list_state_candidates(project_id)
        return [asdict(candidate) for candidate in candidates]

    @app.post("/api/state-candidates/{state_candidate_id}/accept")
    def accept_state_candidate(state_candidate_id: str) -> dict[str, Any]:
        try:
            result = state_service.accept_state_candidate(state_candidate_id)
        except RepositoryNotFoundError:
            raise _not_found("state_candidate", state_candidate_id) from None
        except StaleStateCandidateError as error:
            # The candidate's source Canon chapters moved after generation:
            # refuse rather than baking inherited state onto changed canon.
            raise _stale_state_canon(error) from error
        except StateCandidateStateError as error:
            raise _stale_state_candidate(error) from error
        return {
            "applied_state": _applied_state_payload(
                state_service, result.applied_state
            ),
            "candidate": asdict(result.candidate),
        }

    @app.post("/api/state-candidates/{state_candidate_id}/reject")
    def reject_state_candidate(state_candidate_id: str) -> dict[str, Any]:
        try:
            candidate = state_service.reject_state_candidate(state_candidate_id)
        except RepositoryNotFoundError:
            raise _not_found("state_candidate", state_candidate_id) from None
        except StateCandidateStateError as error:
            raise _stale_state_candidate(error) from error
        return asdict(candidate)

    @app.get("/api/projects/{project_id}/applied-state")
    def get_applied_state(project_id: str) -> dict[str, Any]:
        if repository.get_project(project_id) is None:
            raise _not_found("project", project_id)
        applied = state_service.get_applied_state(project_id)
        if applied is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail={"code": "not_found", "resource": "applied_state"},
            )
        return _applied_state_payload(state_service, applied)

    return app


app = create_app(enable_director_driver=True)
