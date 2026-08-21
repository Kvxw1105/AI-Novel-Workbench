from __future__ import annotations

import os
from dataclasses import asdict
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, status
from fastapi.middleware.cors import CORSMiddleware

from . import adapters
from .repository import (
    NovelRepository,
    RepositoryNotFoundError,
    StaleRevisionError,
)
from .schemas import CandidateCreate, ChapterUpdate, ProjectCreate
from .service import CreationService, StaleCandidateError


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


def create_app(database_path: str | Path | None = None) -> FastAPI:
    resolved_path = Path(
        database_path
        or os.environ.get("NOVEL_WORKBENCH_DB", "data/workbench.db")
    )
    repository = NovelRepository(resolved_path)
    model_adapter = adapters.build_model_adapter()
    service = CreationService(repository, model_adapter)
    app = FastAPI(title="AI Novel Workbench Local API", version="0.1.0")
    app.state.repository = repository
    app.state.creation_service = service
    app.add_middleware(
        CORSMiddleware,
        allow_origins=[
            "http://127.0.0.1:5173",
            "http://localhost:5173",
            "http://127.0.0.1:4174",
            "http://localhost:4174",
        ],
        allow_credentials=False,
        allow_methods=["GET", "POST", "PATCH", "OPTIONS"],
        allow_headers=["Content-Type"],
    )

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
        return asdict(result)

    return app


app = create_app()
