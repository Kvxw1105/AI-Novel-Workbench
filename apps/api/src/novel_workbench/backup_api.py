"""HTTP router for single-project backup export / import."""

from __future__ import annotations

import io
import re
from dataclasses import asdict
from typing import Any

from fastapi import APIRouter, HTTPException, Request, status
from fastapi.responses import StreamingResponse

from .backup import (
    MAX_IMPORT_BYTES,
    BackupNotFoundError,
    BackupService,
    BackupValidationError,
)

# 413/422 constants are plain ints for cross-starlette stability: newer
# releases renamed both the 413 and the 422 starlette constants (same
# convention as api.py's 422 handling).
_HTTP_413_CONTENT_TOO_LARGE = 413
_HTTP_422_UNPROCESSABLE_CONTENT = 422

_BOUNDARY_RE = re.compile(r"\bboundary\s*=\s*\"?([^\";]+)\"?", re.IGNORECASE)
_NAME_RE = re.compile(r"\bname\s*=\s*\"?([^\";]+)\"?")


def _validation_status(code: str) -> int:
    if code == "too_large":
        return _HTTP_413_CONTENT_TOO_LARGE
    if code in ("unsupported_schema", "invalid_payload"):
        return _HTTP_422_UNPROCESSABLE_CONTENT
    return status.HTTP_400_BAD_REQUEST


async def _read_upload_part(request: Request) -> bytes:
    """Read the raw ``file`` field of a multipart/form-data body.

    The shared runtime does not ship python-multipart, which FastAPI's
    ``UploadFile`` dependency requires at route-definition time. Instead the
    body is read with a small stdlib-only multipart reader — the wire format
    is unchanged (multipart field ``"file"``), and the read is bounded by
    MAX_IMPORT_BYTES so oversized uploads are rejected before any parsing.
    """
    match = _BOUNDARY_RE.search(request.headers.get("content-type", ""))
    if match is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={"code": "invalid_payload", "message": "上传内容不是合法的 multipart 请求。"},
        )
    boundary = match.group(1).encode("utf-8")
    chunks: list[bytes] = []
    total = 0
    async for chunk in request.stream():
        total += len(chunk)
        if total > MAX_IMPORT_BYTES:
            raise HTTPException(
                status_code=_HTTP_413_CONTENT_TOO_LARGE,
                detail={"code": "too_large", "message": "备份文件超过大小上限。"},
            )
        chunks.append(chunk)
    body = b"".join(chunks)

    # Each part between delimiters is "<CRLF>headers<CRLF><CRLF>content<CRLF>".
    for part in body.split(b"--" + boundary):
        part = part.lstrip(b"\r\n")
        header_blob, separator, content = part.partition(b"\r\n\r\n")
        if not separator:
            continue
        name_match = _NAME_RE.search(header_blob.decode("latin-1"))
        if name_match and name_match.group(1) == "file":
            return content[:-2] if content.endswith(b"\r\n") else content
    raise HTTPException(
        status_code=status.HTTP_400_BAD_REQUEST,
        detail={"code": "invalid_payload", "message": "multipart 请求缺少文件字段。"},
    )


def create_backup_router(backup_service: BackupService) -> APIRouter:
    router = APIRouter(prefix="/api/backup")

    @router.get("/projects/{project_id}/export")
    def export_project(project_id: str) -> StreamingResponse:
        try:
            payload = backup_service.export_project(project_id)
        except BackupNotFoundError:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail={
                    "code": "not_found",
                    "resource": "project",
                    "resource_id": project_id,
                },
            ) from None
        filename = f"ai-novel-backup-{project_id[:8]}.zip"
        return StreamingResponse(
            io.BytesIO(payload),
            media_type="application/zip",
            headers={"Content-Disposition": f'attachment; filename="{filename}"'},
        )

    @router.post("/import", status_code=status.HTTP_201_CREATED)
    async def import_backup(request: Request) -> dict[str, Any]:
        data = await _read_upload_part(request)
        try:
            result = backup_service.import_archive(data)
        except BackupValidationError as error:
            raise HTTPException(
                status_code=_validation_status(error.code),
                detail={"code": error.code, "message": error.message},
            ) from error
        return {"project": asdict(result.project), "imported": result.imported}

    return router