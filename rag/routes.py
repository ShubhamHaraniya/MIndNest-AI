"""rag.routes: merged from 2 files of the old `mindnest` package.

Sections below keep the original file names in their banners."""

import asyncio
import io
import logging
import re
import unicodedata
import time
import httpx
from datetime import datetime, UTC
from typing import Annotated, Literal, Any
from urllib.parse import quote, urlparse
from uuid import UUID, uuid4
from fastapi import APIRouter, File, Form, Request, Response, UploadFile, Query
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from backend.deps import AuthUser, LimiterDep, QueueDep, StorageDep, UserDbDep, ModelsDep
from backend.core import AppError, get_settings
from rag.ingest import ALLOWED_TYPES, extension_of, looks_like
from rag.retrieve import RAG_MODES, RERANK_CHARS, RRF_K


# ==================================================================================================
# rag/routes_materials.py
#
# Uploading, listing, downloading and deleting study materials.
# ==================================================================================================

router = APIRouter(tags=["materials"])
logger = logging.getLogger("mindnest.materials")

Kind = Literal["material", "past_paper", "note", "assignment"]
INLINE_TYPES = {"application/pdf", "image/png", "image/jpeg", "text/plain"}


def clean_filename(name: str) -> str:
    """Display name only: no folders, no control characters, bounded length."""
    name = name.replace("\\", "/").rsplit("/", 1)[-1]
    name = "".join(ch for ch in unicodedata.normalize("NFC", name) if ch.isprintable())
    name = name.strip().strip(".")
    return name[:200] or "file"


class MaterialOut(BaseModel):
    id: UUID
    subject_id: UUID
    filename: str
    kind: Kind
    mime_type: str | None
    size_bytes: int | None
    status: Literal["uploaded", "processing", "ready", "failed"]
    # A short code (for example "no_text"), not prose, so the web app can show it in the
    # user's language.
    error: str | None
    stage: str | None
    language: Literal["en", "hi", "gu"] | None
    chunk_count: int
    module: str | None
    last_opened_at: datetime | None
    created_at: datetime
    updated_at: datetime


class MaterialPatch(BaseModel):
    """Fields a student may change on a file. `module` set to null or an empty string clears it."""

    module: str | None = Field(default=None, max_length=80)
    kind: Kind | None = None


_SELECT = """
  SELECT m.id, m.subject_id, m.filename, m.kind, m.mime_type, m.size_bytes, m.status,
         m.error, m.language, m.module, m.last_opened_at, m.created_at, m.updated_at,
         (SELECT j.stage FROM ingestion_jobs j WHERE j.material_id = m.id
            ORDER BY j.created_at DESC LIMIT 1) AS stage,
         (SELECT count(*) FROM chunks c WHERE c.material_id = m.id) AS chunk_count
  FROM materials m
  WHERE m.deleted_at IS NULL
"""


async def _fetch(session: AsyncSession, material_id: UUID) -> MaterialOut:
    row = (
        (await session.execute(text(f"{_SELECT} AND m.id = :id"), {"id": material_id}))
        .mappings()
        .first()
    )
    if row is None:
        raise AppError(404, "not_found", "Material not found.")
    return MaterialOut(**row)


async def _read_limited(file: UploadFile, limit: int) -> bytes:
    parts: list[bytes] = []
    total = 0
    while part := await file.read(1024 * 1024):
        total += len(part)
        if total > limit:
            raise AppError(413, "file_too_large", "That file is larger than the upload limit.")
        parts.append(part)
    return b"".join(parts)


@router.post("/subjects/{subject_id}/materials", status_code=201, response_model=MaterialOut)
async def upload_material(
    subject_id: UUID,
    request: Request,
    user: AuthUser,
    db: UserDbDep,
    storage: StorageDep,
    queue: QueueDep,
    limiter: LimiterDep,
    file: Annotated[UploadFile, File()],
    kind: Annotated[Kind, Form()] = "material",
    module: Annotated[str | None, Form(max_length=80)] = None,
) -> MaterialOut:
    settings = get_settings()
    limit = settings.max_upload_mb * 1024 * 1024
    declared = request.headers.get("content-length")
    if declared and declared.isdigit() and int(declared) > limit + 1024 * 1024:
        raise AppError(413, "file_too_large", "That file is larger than the upload limit.")
    await limiter.check(f"upload:{user.id}", 60, 3600)

    filename = clean_filename(file.filename or "file")
    extension = extension_of(filename)
    if extension not in ALLOWED_TYPES:
        raise AppError(415, "unsupported_type", "This file type is not supported.")

    data = await _read_limited(file, limit)
    if not data:
        raise AppError(422, "empty_file", "That file is empty.")
    if not looks_like(extension, data[:4096]):
        raise AppError(415, "unsupported_type", "This file does not match its type.")

    # The subject must be visible to this user (row-level security hides everyone else's).
    async with db.session() as session:
        found = (
            await session.execute(text("SELECT 1 FROM subjects WHERE id = :id"), {"id": subject_id})
        ).scalar_one_or_none()
    if found is None:
        raise AppError(404, "not_found", "Subject not found.")

    material_id = uuid4()
    # The key never contains the user's filename, so odd names cannot cause path problems.
    storage_key = f"materials/{user.id}/{material_id}.{extension}"
    mime = ALLOWED_TYPES[extension]
    await asyncio.to_thread(storage.put, storage_key, io.BytesIO(data), mime)
    try:
        async with db.session() as session:
            await session.execute(
                text(
                    "INSERT INTO materials (id, subject_id, owner_id, kind, filename, mime_type, "
                    "size_bytes, storage_key, module) VALUES (:id, :subject, :owner, :kind, :filename, "
                    ":mime, :size, :key, :module)"
                ),
                {
                    "id": material_id,
                    "subject": subject_id,
                    "owner": user.id,
                    "kind": kind,
                    "filename": filename,
                    "mime": mime,
                    "size": len(data),
                    "key": storage_key,
                    "module": (module or "").strip() or None,
                },
            )
            material = await _fetch(session, material_id)
    except Exception:
        await asyncio.to_thread(storage.delete, storage_key)
        raise

    try:
        await queue.enqueue_ingestion(material_id, user.id)
    except Exception:
        # The file is safe and the row exists; the user can press Retry.
        logger.warning("Could not enqueue ingestion for %s", material_id, exc_info=True)
    return material


@router.get("/subjects/{subject_id}/materials", response_model=list[MaterialOut])
async def list_materials(subject_id: UUID, _user: AuthUser, db: UserDbDep) -> list[MaterialOut]:
    async with db.session() as session:
        visible = (
            await session.execute(text("SELECT 1 FROM subjects WHERE id = :id"), {"id": subject_id})
        ).scalar_one_or_none()
        if visible is None:
            raise AppError(404, "not_found", "Subject not found.")
        rows = (
            (
                await session.execute(
                    text(f"{_SELECT} AND m.subject_id = :id ORDER BY m.created_at DESC LIMIT 500"),
                    {"id": subject_id},
                )
            )
            .mappings()
            .all()
        )
    return [MaterialOut(**row) for row in rows]


@router.get("/materials/{material_id}", response_model=MaterialOut)
async def get_material(material_id: UUID, _user: AuthUser, db: UserDbDep) -> MaterialOut:
    async with db.session() as session:
        return await _fetch(session, material_id)


@router.get("/materials/{material_id}/download")
async def download_material(
    material_id: UUID,
    _user: AuthUser,
    db: UserDbDep,
    storage: StorageDep,
    inline: bool = False,
) -> StreamingResponse:
    async with db.session() as session:
        row = (
            (
                await session.execute(
                    text(
                        "SELECT filename, storage_key, mime_type FROM materials "
                        "WHERE id = :id AND deleted_at IS NULL"
                    ),
                    {"id": material_id},
                )
            )
            .mappings()
            .first()
        )
    if row is None:
        raise AppError(404, "not_found", "Material not found.")
    async with db.session() as session:
        await session.execute(
            text("UPDATE materials SET last_opened_at = now() WHERE id = :id"), {"id": material_id}
        )
    ascii_name = re.sub(r'[^A-Za-z0-9._ -]', "_", row["filename"]) or "file"
    # Only types a browser can show safely are ever served inline (for the preview pane); anything
    # else, and every download, stays an attachment.
    show_inline = inline and row["mime_type"] in INLINE_TYPES
    disposition = f"{'inline' if show_inline else 'attachment'}; filename=\"{ascii_name}\"; filename*=UTF-8''{quote(row['filename'])}"
    headers = {"Content-Disposition": disposition, "X-Content-Type-Options": "nosniff"}
    if show_inline:
        # The preview pane is a frame on this same site; nobody else may frame the file.
        headers["X-Frame-Options"] = "SAMEORIGIN"
        headers["Content-Security-Policy"] = "frame-ancestors 'self'"
    return StreamingResponse(
        storage.iter_bytes(row["storage_key"]),
        media_type=row["mime_type"] or "application/octet-stream",
        headers=headers,
    )


@router.post("/materials/{material_id}/open", status_code=204)
async def mark_opened(material_id: UUID, _user: AuthUser, db: UserDbDep) -> Response:
    """The student looked at this file (or inspected a chat source from it)."""
    async with db.session() as session:
        found = (
            await session.execute(
                text(
                    "UPDATE materials SET last_opened_at = now() "
                    "WHERE id = :id AND deleted_at IS NULL RETURNING 1"
                ),
                {"id": material_id},
            )
        ).scalar_one_or_none()
    if found is None:
        raise AppError(404, "not_found", "Material not found.")
    return Response(status_code=204)


@router.patch("/materials/{material_id}", response_model=MaterialOut)
async def update_material(material_id: UUID, body: MaterialPatch, _user: AuthUser, db: UserDbDep) -> MaterialOut:
    async with db.session() as session:
        await _fetch(session, material_id)  # 404 for anything that is not the student's own
        if "module" in body.model_fields_set:
            await session.execute(
                text("UPDATE materials SET module = :m, updated_at = now() WHERE id = :id"),
                {"m": (body.module or "").strip() or None, "id": material_id},
            )
        if body.kind is not None:
            await session.execute(
                text("UPDATE materials SET kind = :k, updated_at = now() WHERE id = :id"),
                {"k": body.kind, "id": material_id},
            )
        return await _fetch(session, material_id)


@router.post("/materials/{material_id}/retry", response_model=MaterialOut)
async def retry_material(
    material_id: UUID, user: AuthUser, db: UserDbDep, queue: QueueDep
) -> MaterialOut:
    async with db.session() as session:
        current = await _fetch(session, material_id)
        if current.status not in {"failed", "uploaded"}:
            raise AppError(409, "not_retryable", "This material is already being processed.")
        await session.execute(
            text(
                "UPDATE materials SET status = 'uploaded', error = NULL, updated_at = now() "
                "WHERE id = :id"
            ),
            {"id": material_id},
        )
        material = await _fetch(session, material_id)
    try:
        await queue.enqueue_ingestion(material_id, user.id)
    except Exception:
        logger.warning("Could not enqueue ingestion for %s", material_id, exc_info=True)
    return material


@router.delete("/materials/{material_id}", status_code=204)
async def delete_material(
    material_id: UUID, _user: AuthUser, db: UserDbDep, storage: StorageDep
) -> Response:
    async with db.session() as session:
        key = (
            await session.execute(
                text("DELETE FROM materials WHERE id = :id RETURNING storage_key"),
                {"id": material_id},
            )
        ).scalar_one_or_none()
    if key is None:
        raise AppError(404, "not_found", "Material not found.")
    try:
        await asyncio.to_thread(storage.delete, key)
    except Exception:
        logger.warning("Could not delete stored file %s", key, exc_info=True)
    return Response(status_code=204)

# ---- from routes_search: Search across everything a student owns, for the search box and command palette (Ctrl/Cmd+K).

search_router = APIRouter(tags=["search"])

PER_GROUP = 5
MIN_LENGTH = 2


class Hit(BaseModel):
    id: UUID
    title: str
    detail: str | None = None
    href: str


class SearchOut(BaseModel):
    query: str
    subjects: list[Hit]
    materials: list[Hit]
    quizzes: list[Hit]
    assignments: list[Hit]
    conversations: list[Hit]
    exams: list[Hit]


def _like(term: str) -> str:
    escaped = term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


@search_router.get("/search", response_model=SearchOut)
async def search(
    _user: AuthUser, db: UserDbDep, q: Annotated[str, Query(max_length=100)] = ""
) -> SearchOut:
    term = q.strip()
    empty = SearchOut(query=term, subjects=[], materials=[], quizzes=[], assignments=[], conversations=[], exams=[])
    if len(term) < MIN_LENGTH:
        return empty
    params: dict[str, Any] = {"q": _like(term), "n": PER_GROUP}
    async with db.session() as session:

        async def rows(sql: str) -> list[Any]:
            return list((await session.execute(text(sql), params)).mappings().all())

        subjects = await rows(
            r"SELECT id, name, course_code FROM subjects WHERE archived_at IS NULL "
            r"AND (name ILIKE :q ESCAPE '\' OR course_code ILIKE :q ESCAPE '\') ORDER BY updated_at DESC LIMIT :n"
        )
        materials = await rows(
            r"SELECT m.id, m.filename, m.subject_id, s.name AS subject FROM materials m "
            r"LEFT JOIN subjects s ON s.id = m.subject_id WHERE m.deleted_at IS NULL "
            r"AND m.filename ILIKE :q ESCAPE '\' ORDER BY m.created_at DESC LIMIT :n"
        )
        quizzes = await rows(
            r"SELECT z.id, z.title, s.name AS subject FROM quizzes z LEFT JOIN subjects s ON s.id = z.subject_id "
            r"WHERE z.title ILIKE :q ESCAPE '\' ORDER BY z.created_at DESC LIMIT :n"
        )
        assignments = await rows(
            r"SELECT a.id, a.title, s.name AS subject FROM assignments a LEFT JOIN subjects s ON s.id = a.subject_id "
            r"WHERE a.title ILIKE :q ESCAPE '\' ORDER BY a.updated_at DESC LIMIT :n"
        )
        conversations = await rows(
            r"SELECT id, title FROM conversations WHERE title ILIKE :q ESCAPE '\' ORDER BY updated_at DESC LIMIT :n"
        )
        exams = await rows(
            r"SELECT e.id, e.title, e.exam_on, s.name AS subject FROM exams e LEFT JOIN subjects s ON s.id = e.subject_id "
            r"WHERE e.title ILIKE :q ESCAPE '\' ORDER BY e.exam_on DESC LIMIT :n"
        )
    return SearchOut(
        query=term,
        subjects=[Hit(id=r["id"], title=r["name"], detail=r["course_code"], href=f"/subjects/{r['id']}") for r in subjects],
        materials=[
            Hit(id=r["id"], title=r["filename"], detail=r["subject"],
                href=f"/subjects/{r['subject_id']}" if r["subject_id"] else "/library")
            for r in materials
        ],
        quizzes=[Hit(id=r["id"], title=r["title"], detail=r["subject"], href=f"/quizzes/{r['id']}") for r in quizzes],
        assignments=[Hit(id=r["id"], title=r["title"], detail=r["subject"], href=f"/assignments/{r['id']}") for r in assignments],
        conversations=[Hit(id=r["id"], title=r["title"], href=f"/chat?c={r['id']}") for r in conversations],
        exams=[Hit(id=r["id"], title=r["title"], detail=r["subject"] or r["exam_on"].isoformat(), href="/planner") for r in exams],
    )


# ==================================================================================================
# rag/routes_models.py
#
# Settings > Local retrieval models: what the embedding and reranking models really are.
#
# These two models run on the student's own laptop (the model service on the host), never in the
# cloud, and they are not language models: they turn text into vectors and order search results.
# Everything below is read from the running service. When it cannot be reached the answer says so
# instead of showing configured-looking values.
# ==================================================================================================

router_models = APIRouter(prefix="/settings/models", tags=["settings"])
logger_status = logging.getLogger("mindnest.models.status")


class ModelPart(BaseModel):
    name: str
    # None means the service did not say (for example before the first request loads the model).
    loaded: bool | None
    device: str | None


class ModelsStatus(BaseModel):
    reachable: bool
    # Why it is not reachable: no answer, or a service too old to report its configuration.
    problem: Literal["unreachable", "unsupported", "bad_response"] | None
    checked_at: datetime
    latency_ms: int | None
    # host:port of the service, so a student can see it is their own machine.
    service: str
    backend: str | None
    embedding: ModelPart | None
    reranker: ModelPart | None
    dim: int | None
    expected_dim: int
    dim_matches: bool | None
    cuda_available: bool | None
    gpu_name: str | None
    precision: str | None
    max_seq_length: int | None
    embed_batch_size: int | None
    rerank_batch_size: int | None
    # How retrieval uses them (constants from the code, not measurements).
    modes: list[str]
    rerank_chars: int
    rrf_k: int


def _int(value: Any) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def _opt_str(value: Any) -> str | None:
    return value if isinstance(value, str) else None


def _opt_bool(value: Any) -> bool | None:
    return value if isinstance(value, bool) else None


@router_models.get("", response_model=ModelsStatus)
async def models_status(_user: AuthUser, models: ModelsDep) -> ModelsStatus:
    settings = get_settings()
    base: dict[str, Any] = {
        "checked_at": datetime.now(UTC),
        "service": urlparse(settings.model_service_url).netloc or settings.model_service_url,
        "expected_dim": settings.embedding_dim,
        "modes": list(RAG_MODES),
        "rerank_chars": RERANK_CHARS,
        "rrf_k": RRF_K,
        "backend": None,
        "embedding": None,
        "reranker": None,
        "dim": None,
        "dim_matches": None,
        "cuda_available": None,
        "gpu_name": None,
        "precision": None,
        "max_seq_length": None,
        "embed_batch_size": None,
        "rerank_batch_size": None,
        "latency_ms": None,
    }
    status = getattr(models, "status", None)
    if not callable(status):
        return ModelsStatus(reachable=False, problem="unsupported", **base)

    started = time.perf_counter()
    try:
        body = await status()
    except (httpx.HTTPError, OSError):
        logger_status.info("model service status check failed", exc_info=True)
        return ModelsStatus(reachable=False, problem="unreachable", **base)
    except ValueError:
        return ModelsStatus(reachable=False, problem="bad_response", **base)
    base["latency_ms"] = round((time.perf_counter() - started) * 1000)

    if not isinstance(body, dict):
        return ModelsStatus(reachable=False, problem="bad_response", **{**base, "latency_ms": None})
    embed_name, rerank_name = body.get("embed_model"), body.get("rerank_model")
    if not isinstance(embed_name, str) or not isinstance(rerank_name, str):
        return ModelsStatus(reachable=False, problem="bad_response", **{**base, "latency_ms": None})
    dim = _int(body.get("dim"))
    base.update(
        backend=_opt_str(body.get("backend")),
        embedding=ModelPart(
            name=embed_name,
            loaded=_opt_bool(body.get("embedder_loaded")),
            device=_opt_str(body.get("embedder_device")),
        ),
        reranker=ModelPart(
            name=rerank_name,
            loaded=_opt_bool(body.get("reranker_loaded")),
            device=_opt_str(body.get("reranker_device")),
        ),
        dim=dim,
        dim_matches=None if dim is None else dim == settings.embedding_dim,
        cuda_available=_opt_bool(body.get("cuda_available")),
        gpu_name=_opt_str(body.get("gpu_name")),
        precision=_opt_str(body.get("precision")),
        max_seq_length=_int(body.get("max_seq_length")),
        embed_batch_size=_int(body.get("embed_batch_size")),
        rerank_batch_size=_int(body.get("rerank_batch_size")),
    )
    return ModelsStatus(reachable=True, problem=None, **base)
