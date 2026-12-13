"""rag.ingest: merged from 4 files of the old `mindnest` package.

Sections below keep the original file names in their banners."""

import re
import io
import logging
import asyncio
import hashlib
import math
import httpx
from dataclasses import dataclass, field
from typing import Literal, Protocol
from collections import Counter
from uuid import UUID
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from backend.core import user_session, Settings, ObjectStorage


# ==================================================================================================
# rag/chunking.py
#
# Splitting extracted text into passages that fit the embedding model.
# ==================================================================================================

# ---- from language: Script-based language detection for the three supported languages.

Language = Literal["en", "hi", "gu"]


def detect_language(text: str) -> Language:
    """Guess English, Hindi or Gujarati from the writing system.

    Devanagari letters mean Hindi and Gujarati letters mean Gujarati (Marathi and Sanskrit
    also use Devanagari and will read as Hindi, which is acceptable for retrieval). A script
    needs about a third of all letters to win, so English text with a Hindi word stays English.
    """
    devanagari = gujarati = latin = 0
    for ch in text:
        code = ord(ch)
        if 0x0900 <= code <= 0x097F:
            devanagari += 1
        elif 0x0A80 <= code <= 0x0AFF:
            gujarati += 1
        elif ch.isascii() and ch.isalpha():
            latin += 1
    total = devanagari + gujarati + latin
    if total == 0:
        return "en"
    if gujarati >= devanagari and gujarati / total >= 0.3:
        return "gu"
    if devanagari > gujarati and devanagari / total >= 0.3:
        return "hi"
    return "en"
# Sentence ends in English (. ! ?) and Hindi/Gujarati (danda । and double danda ॥).
_SENTENCE_END = re.compile(r"(?<=[.!?।॥])\s+")
_PARAGRAPH = re.compile(r"\n\s*\n")


@dataclass(frozen=True)
class Segment:
    """A piece of a document with its location, before it is split into chunks."""

    text: str
    page: int | None = None
    section: str | None = None


@dataclass(frozen=True)
class Chunk:
    text: str
    page: int | None
    section: str | None
    language: Language


def _hard_split(text: str, max_chars: int) -> list[str]:
    """Last resort for text with no sentence ends: cut at spaces, or mid-word if there are none."""
    pieces: list[str] = []
    while len(text) > max_chars:
        cut = text.rfind(" ", 0, max_chars)
        if cut < max_chars // 2:
            cut = max_chars
        pieces.append(text[:cut].strip())
        text = text[cut:].strip()
    if text:
        pieces.append(text)
    return pieces


def _split_long(paragraph: str, max_chars: int) -> list[str]:
    pieces: list[str] = []
    current = ""
    for sentence in _SENTENCE_END.split(paragraph):
        if len(sentence) > max_chars:
            if current:
                pieces.append(current)
                current = ""
            pieces.extend(_hard_split(sentence, max_chars))
        elif not current:
            current = sentence
        elif len(current) + 1 + len(sentence) <= max_chars:
            current += " " + sentence
        else:
            pieces.append(current)
            current = sentence
    if current:
        pieces.append(current)
    return pieces


def _overlap_tail(text: str, overlap: int) -> str:
    """The end of the previous chunk, started at a word boundary, repeated at the start of the
    next chunk so a sentence cut by a chunk edge is still found by search."""
    if overlap <= 0 or len(text) <= overlap:
        return ""
    tail = text[-overlap:]
    space = tail.find(" ")
    return tail[space + 1 :] if space != -1 else ""


def split_text(text: str, max_chars: int = 800, overlap: int = 120) -> list[str]:
    """Split text into chunks of at most max_chars, preferring paragraph and sentence edges."""
    # Pieces cut from a long paragraph are made smaller than max_chars so the overlap carried
    # from the previous chunk still fits in front of them.
    piece_limit = max(max_chars - max(overlap, 0), max_chars // 2)
    pieces: list[str] = []
    for paragraph in _PARAGRAPH.split(text):
        # PDFs break lines in the middle of sentences, so fold single newlines into spaces.
        paragraph = re.sub(r"\s+", " ", paragraph).strip()
        if not paragraph:
            continue
        if len(paragraph) <= max_chars:
            pieces.append(paragraph)
        else:
            pieces.extend(_split_long(paragraph, piece_limit))

    chunks: list[str] = []
    current = ""
    for piece in pieces:
        if not current:
            current = piece
        elif len(current) + 1 + len(piece) <= max_chars:
            current += "\n" + piece
        else:
            chunks.append(current)
            tail = _overlap_tail(current, overlap)
            current = f"{tail}\n{piece}" if tail and len(tail) + 1 + len(piece) <= max_chars else piece
    if current:
        chunks.append(current)
    return chunks


def chunk_segments(segments: list[Segment], max_chars: int, overlap: int) -> list[Chunk]:
    chunks: list[Chunk] = []
    for segment in segments:
        for piece in split_text(segment.text, max_chars, overlap):
            # Skip fragments with no letters or digits (page numbers, rules, stray symbols).
            if sum(ch.isalnum() for ch in piece) < 4:
                continue
            chunks.append(Chunk(piece, segment.page, segment.section, detect_language(piece)))
    return chunks


# ==================================================================================================
# rag/filetypes.py
#
# Which uploads are accepted, shared by the API (at upload) and the worker (before parsing).
#
# The extension decides the type, never the client-supplied Content-Type, and the first bytes
# must agree with it, so a renamed executable is rejected.
# ==================================================================================================

ALLOWED_TYPES: dict[str, str] = {
    "pdf": "application/pdf",
    "pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "txt": "text/plain",
    "md": "text/markdown",
    "png": "image/png",
    "jpg": "image/jpeg",
    "jpeg": "image/jpeg",
    "webp": "image/webp",
}

IMAGE_EXTENSIONS = {"png", "jpg", "jpeg", "webp"}


def extension_of(filename: str) -> str:
    return filename.rsplit(".", 1)[-1].lower() if "." in filename else ""


def looks_like(extension: str, head: bytes) -> bool:
    """True when the leading bytes are plausible for the extension."""
    if extension == "pdf":
        return b"%PDF-" in head[:1024]
    if extension in {"pptx", "docx"}:
        return head.startswith(b"PK\x03\x04")
    if extension == "png":
        return head.startswith(b"\x89PNG\r\n\x1a\n")
    if extension in {"jpg", "jpeg"}:
        return head.startswith(b"\xff\xd8\xff")
    if extension == "webp":
        return head[:4] == b"RIFF" and head[8:12] == b"WEBP"
    if extension in {"txt", "md"}:
        return b"\x00" not in head[:4096]
    return False


# ==================================================================================================
# rag/parsing.py
#
# Turning an uploaded file into text segments.
#
# Typed documents are read directly. Scanned PDF pages and photos go through OCR (Tesseract),
# which is slower and less exact, so it only runs where there is no text to read.
# ==================================================================================================

logger = logging.getLogger("mindnest.parsing")

# A PDF page with fewer characters than this is treated as a scan and sent to OCR.
MIN_PAGE_TEXT_CHARS = 20


class IngestError(Exception):
    """A failure with a short code that the web app shows in the user's language."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


@dataclass
class Parsed:
    segments: list[Segment] = field(default_factory=list)
    # 0-based indexes of PDF pages with no text layer.
    ocr_pages: list[int] = field(default_factory=list)
    # True when the whole file is a picture.
    ocr_image: bool = False

    @property
    def needs_ocr(self) -> bool:
        return bool(self.ocr_pages) or self.ocr_image


def parse_document(extension: str, data: bytes) -> Parsed:
    try:
        if extension == "pdf":
            return _parse_pdf(data)
        if extension == "pptx":
            return _parse_pptx(data)
        if extension == "docx":
            return _parse_docx(data)
        if extension in {"txt", "md"}:
            return _parse_text(data, markdown=extension == "md")
        if extension in IMAGE_EXTENSIONS:
            return Parsed(ocr_image=True)
    except IngestError:
        raise
    except Exception as exc:
        logger.warning("Could not parse a %s file", extension, exc_info=True)
        raise IngestError("unreadable_file") from exc
    raise IngestError("unsupported_type")


def _parse_pdf(data: bytes) -> Parsed:
    from pypdf import PdfReader

    reader = PdfReader(io.BytesIO(data))
    if reader.is_encrypted:
        # Many "protected" PDFs open with an empty password; anything else cannot be read.
        if not reader.decrypt(""):
            raise IngestError("encrypted_file")
    parsed = Parsed()
    for index, page in enumerate(reader.pages):
        text = (page.extract_text() or "").strip()
        if len(text) < MIN_PAGE_TEXT_CHARS:
            parsed.ocr_pages.append(index)
        else:
            parsed.segments.append(Segment(text, page=index + 1))
    return parsed


def _shape_text(shape, parts: list[str]) -> None:  # type: ignore[no-untyped-def]
    if getattr(shape, "has_text_frame", False) and shape.has_text_frame:
        text = "\n".join(p.text for p in shape.text_frame.paragraphs).strip()
        if text:
            parts.append(text)
    if getattr(shape, "has_table", False) and shape.has_table:
        for row in shape.table.rows:
            cells = [cell.text.strip() for cell in row.cells if cell.text.strip()]
            if cells:
                parts.append(" | ".join(cells))
    children = getattr(shape, "shapes", None)  # grouped shapes
    if children is not None:
        for child in children:
            _shape_text(child, parts)


def _parse_pptx(data: bytes) -> Parsed:
    from pptx import Presentation

    presentation = Presentation(io.BytesIO(data))
    parsed = Parsed()
    for number, slide in enumerate(presentation.slides, start=1):
        parts: list[str] = []
        for shape in slide.shapes:
            _shape_text(shape, parts)
        if slide.has_notes_slide:
            notes = slide.notes_slide.notes_text_frame
            if notes is not None and notes.text.strip():
                parts.append(notes.text.strip())
        title = None
        if slide.shapes.title is not None and slide.shapes.title.has_text_frame:
            title = slide.shapes.title.text_frame.text.strip() or None
        if parts:
            parsed.segments.append(Segment("\n\n".join(parts), page=number, section=title))
    return parsed


def _parse_docx(data: bytes) -> Parsed:
    from docx import Document

    document = Document(io.BytesIO(data))
    parsed = Parsed()
    section: str | None = None
    buffer: list[str] = []

    def flush() -> None:
        text = "\n\n".join(buffer).strip()
        if text:
            parsed.segments.append(Segment(text, section=section))
        buffer.clear()

    for paragraph in document.paragraphs:
        text = paragraph.text.strip()
        if not text:
            continue
        style = paragraph.style.name if paragraph.style is not None else ""
        if style and style.lower().startswith(("heading", "title")):
            flush()
            section = text[:200]
        buffer.append(text)
    flush()

    for table in document.tables:
        rows = []
        for row in table.rows:
            cells = [cell.text.strip() for cell in row.cells if cell.text.strip()]
            if cells:
                rows.append(" | ".join(cells))
        if rows:
            parsed.segments.append(Segment("\n".join(rows), section="table"))
    return parsed


def _decode(data: bytes) -> str:
    # UTF-16 is only trusted when it announces itself with a byte-order mark: without one,
    # almost any even-length byte string "decodes" as UTF-16 into nonsense.
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        try:
            return data.decode("utf-16")
        except UnicodeError:
            pass
    try:
        return data.decode("utf-8-sig")
    except UnicodeError:
        return data.decode("cp1252", errors="replace")


_MD_HEADING = re.compile(r"^(#{1,6})\s+(.*)$", re.MULTILINE)


def _parse_text(data: bytes, markdown: bool) -> Parsed:
    text = _decode(data)
    parsed = Parsed()
    if not markdown:
        if text.strip():
            parsed.segments.append(Segment(text))
        return parsed
    # Split Markdown at headings so each passage knows which section it belongs to.
    matches = list(_MD_HEADING.finditer(text))
    if not matches:
        if text.strip():
            parsed.segments.append(Segment(text))
        return parsed
    intro = text[: matches[0].start()].strip()
    if intro:
        parsed.segments.append(Segment(intro))
    for index, match in enumerate(matches):
        end = matches[index + 1].start() if index + 1 < len(matches) else len(text)
        body = text[match.end() : end].strip()
        if body:
            parsed.segments.append(Segment(body, section=match.group(2).strip()[:200]))
    return parsed


# --- OCR -------------------------------------------------------------------------------------


def _ocr_image(image, languages: str) -> str:  # type: ignore[no-untyped-def]
    import pytesseract

    try:
        return str(pytesseract.image_to_string(image, lang=languages))
    except pytesseract.TesseractError:
        # A missing language pack should degrade to English, not fail the whole upload.
        logger.warning("Tesseract failed with languages %s; retrying with English", languages)
        return str(pytesseract.image_to_string(image, lang="eng"))


def run_ocr(
    extension: str, data: bytes, parsed: Parsed, languages: str, max_pages: int
) -> list[Segment]:
    """OCR the scanned pages (or the image) and return the extra segments."""
    import pytesseract
    from PIL import Image

    try:
        pytesseract.get_tesseract_version()
    except pytesseract.TesseractNotFoundError as exc:
        raise IngestError("ocr_unavailable") from exc

    segments: list[Segment] = []
    if parsed.ocr_image:
        try:
            image = Image.open(io.BytesIO(data))
            image.load()
        except Exception as exc:  # corrupt files and decompression bombs
            raise IngestError("unreadable_file") from exc
        image.thumbnail((4000, 4000))
        text = _ocr_image(image.convert("RGB"), languages).strip()
        if text:
            segments.append(Segment(text, page=1))
        return segments

    if len(parsed.ocr_pages) > max_pages:
        raise IngestError("too_many_scanned_pages")
    import pypdfium2 as pdfium

    document = pdfium.PdfDocument(data)
    try:
        for index in parsed.ocr_pages:
            bitmap = document[index].render(scale=200 / 72)
            text = _ocr_image(bitmap.to_pil().convert("RGB"), languages).strip()
            if text:
                segments.append(Segment(text, page=index + 1))
    finally:
        document.close()
    return segments


# ==================================================================================================
# rag/pipeline.py
#
# The ingestion pipeline: file -> text -> chunks -> embeddings -> database.
#
# Each stage is recorded in ingestion_jobs and committed on its own, so the web app can show
# progress while the work runs. Failures end as a short error code on the material.
# ==================================================================================================

logger_ingest = logging.getLogger("mindnest.ingest")

MAX_CHUNKS_PER_MATERIAL = 20000

type SessionFactory = async_sessionmaker[AsyncSession]


@dataclass(frozen=True)
class EmbedResult:
    model: str
    vectors: list[list[float]]


class Embedder(Protocol):
    async def embed(self, texts: list[str]) -> EmbedResult: ...


class HttpEmbedder:
    """Calls the model service (rag/model_service.py), which runs on the host GPU."""

    def __init__(self, base_url: str, batch_size: int = 16, retry_delay: float = 1.0) -> None:
        self._base_url = base_url.rstrip("/")
        self._batch_size = batch_size
        self._retry_delay = retry_delay

    async def embed(self, texts: list[str]) -> EmbedResult:
        vectors: list[list[float]] = []
        model = ""
        async with httpx.AsyncClient(timeout=httpx.Timeout(300.0, connect=5.0)) as client:
            for start in range(0, len(texts), self._batch_size):
                batch = texts[start : start + self._batch_size]
                data = await self._post_with_retry(client, batch)
                model = data["model"]
                vectors.extend(data["embeddings"])
        return EmbedResult(model, vectors)

    async def _post_with_retry(self, client: httpx.AsyncClient, batch: list[str]) -> dict:  # type: ignore[type-arg]
        last: Exception | None = None
        for attempt in range(3):
            try:
                response = await client.post(f"{self._base_url}/embed", json={"texts": batch})
                if response.status_code >= 500:
                    raise IngestError("embedding_failed")
                response.raise_for_status()
                return response.json()  # type: ignore[no-any-return]
            except (httpx.ConnectError, httpx.ConnectTimeout) as exc:
                last = exc
                await asyncio.sleep(self._retry_delay * 2**attempt)
            except httpx.HTTPError as exc:
                raise IngestError("embedding_failed") from exc
        raise IngestError("embedding_unreachable") from last


class DeterministicEmbedder:
    """Hash-based vectors for tests and for running without the model service. Texts that share
    words get similar vectors, which is enough to exercise the pipeline; it is not a real model."""

    def __init__(self, dim: int = 1024) -> None:
        self._dim = dim

    async def embed(self, texts: list[str]) -> EmbedResult:
        return EmbedResult("deterministic-test-embedder", [self._vector(t) for t in texts])

    def _vector(self, text_value: str) -> list[float]:
        vector = [0.0] * self._dim
        for word in text_value.lower().split():
            digest = hashlib.sha256(word.encode()).digest()
            vector[int.from_bytes(digest[:4], "big") % self._dim] += 1.0
        norm = math.sqrt(sum(v * v for v in vector)) or 1.0
        return [v / norm for v in vector]


@dataclass(frozen=True)
class MaterialInfo:
    id: UUID
    subject_id: UUID
    filename: str
    storage_key: str
    version: int
    visibility: str


class _Stages:
    """Keeps ingestion_jobs in step with the pipeline."""

    def __init__(self, factory: SessionFactory, owner_id: UUID, material_id: UUID) -> None:
        self._factory = factory
        self._owner_id = owner_id
        self._material_id = material_id

    async def reset(self) -> None:
        async with user_session(self._factory, self._owner_id) as session:
            await session.execute(
                text("DELETE FROM ingestion_jobs WHERE material_id = :id"), {"id": self._material_id}
            )

    async def begin(self, stage: str) -> None:
        async with user_session(self._factory, self._owner_id) as session:
            await session.execute(
                text(
                    "UPDATE ingestion_jobs SET status = 'done', updated_at = now() "
                    "WHERE material_id = :id AND status = 'running'"
                ),
                {"id": self._material_id},
            )
            await session.execute(
                text(
                    "INSERT INTO ingestion_jobs (material_id, stage, status, attempts) "
                    "VALUES (:id, :stage, 'running', 1)"
                ),
                {"id": self._material_id, "stage": stage},
            )

    async def finish(self, error: str | None = None) -> None:
        status = "failed" if error else "done"
        async with user_session(self._factory, self._owner_id) as session:
            await session.execute(
                text(
                    "UPDATE ingestion_jobs SET status = :status, error = :error, updated_at = now() "
                    "WHERE material_id = :id AND status = 'running'"
                ),
                {"id": self._material_id, "status": status, "error": error},
            )


async def _load_material(
    factory: SessionFactory, owner_id: UUID, material_id: UUID
) -> MaterialInfo | None:
    async with user_session(factory, owner_id) as session:
        row = (
            (
                await session.execute(
                    text(
                        "SELECT id, subject_id, filename, storage_key, version, visibility "
                        "FROM materials WHERE id = :id AND deleted_at IS NULL"
                    ),
                    {"id": material_id},
                )
            )
            .mappings()
            .first()
        )
    return MaterialInfo(**row) if row else None


async def _set_status(
    factory: SessionFactory,
    owner_id: UUID,
    material_id: UUID,
    status: str,
    error: str | None = None,
    language: str | None = None,
) -> None:
    async with user_session(factory, owner_id) as session:
        await session.execute(
            text(
                "UPDATE materials SET status = :status, error = :error, "
                "language = COALESCE(:language, language), updated_at = now() WHERE id = :id"
            ),
            {"id": material_id, "status": status, "error": error, "language": language},
        )


def _vector_literal(vector: list[float]) -> str:
    return "[" + ",".join(f"{value:.6g}" for value in vector) + "]"


async def _store_chunks(
    factory: SessionFactory,
    owner_id: UUID,
    material: MaterialInfo,
    chunks: list[Chunk],
    result: EmbedResult,
) -> None:
    rows = [
        {
            "material_id": material.id,
            "version": material.version,
            "subject_id": material.subject_id,
            "owner_id": owner_id,
            "visibility": material.visibility,
            "page": chunk.page,
            "section": chunk.section,
            "text": chunk.text,
            "language": chunk.language,
            "embedding": _vector_literal(vector),
            "model": result.model,
        }
        for chunk, vector in zip(chunks, result.vectors, strict=True)
    ]
    async with user_session(factory, owner_id) as session:
        # Replacing, not appending, makes a retry safe.
        await session.execute(
            text("DELETE FROM chunks WHERE material_id = :id"), {"id": material.id}
        )
        await session.execute(
            text(
                "INSERT INTO chunks (material_id, material_version, subject_id, owner_id, "
                "visibility, page, section, text, language, embedding, embedding_model) "
                "VALUES (:material_id, :version, :subject_id, :owner_id, :visibility, :page, "
                ":section, :text, :language, CAST(:embedding AS vector), :model)"
            ),
            rows,
        )


async def run_ingestion(
    material_id: UUID,
    owner_id: UUID,
    *,
    factory: SessionFactory,
    storage: ObjectStorage,
    embedder: Embedder,
    settings: Settings,
) -> None:
    """Process one material end to end. Never raises: problems are recorded on the material."""
    material = await _load_material(factory, owner_id, material_id)
    if material is None:
        return  # deleted before the worker got to it

    stages = _Stages(factory, owner_id, material_id)
    try:
        await _set_status(factory, owner_id, material_id, "processing")
        await stages.reset()

        await stages.begin("validate")
        data = await asyncio.to_thread(storage.get_bytes, material.storage_key)
        extension = extension_of(material.storage_key)
        if not data or not looks_like(extension, data[:4096]):
            raise IngestError("unreadable_file")

        await stages.begin("parse")
        parsed = await asyncio.to_thread(parse_document, extension, data)
        segments: list[Segment] = list(parsed.segments)

        if parsed.needs_ocr:
            await stages.begin("ocr")
            extra = await asyncio.to_thread(
                run_ocr, extension, data, parsed, settings.ocr_languages, settings.max_ocr_pages
            )
            segments.extend(extra)
            segments.sort(key=lambda s: (s.page is None, s.page or 0))

        await stages.begin("chunk")
        chunks = chunk_segments(segments, settings.chunk_max_chars, settings.chunk_overlap_chars)
        if not chunks:
            raise IngestError("no_text")
        if len(chunks) > MAX_CHUNKS_PER_MATERIAL:
            raise IngestError("too_large")

        await stages.begin("embed")
        result = await embedder.embed([chunk.text for chunk in chunks])
        if len(result.vectors) != len(chunks):
            raise IngestError("embedding_failed")
        if any(len(vector) != settings.embedding_dim for vector in result.vectors):
            raise IngestError("embedding_dimension_mismatch")
        await _store_chunks(factory, owner_id, material, chunks, result)

        await stages.finish()
        language = Counter(chunk.language for chunk in chunks).most_common(1)[0][0]
        await _set_status(factory, owner_id, material_id, "ready", language=language)
    except IngestError as exc:
        await _record_failure(stages, factory, owner_id, material_id, exc.code)
    except Exception:
        logger_ingest.exception("Ingestion of material %s crashed", material_id)
        await _record_failure(stages, factory, owner_id, material_id, "internal")


async def _record_failure(
    stages: _Stages, factory: SessionFactory, owner_id: UUID, material_id: UUID, code: str
) -> None:
    try:
        await stages.finish(error=code)
        await _set_status(factory, owner_id, material_id, "failed", error=code)
    except Exception:
        logger_ingest.exception("Could not record the failure of material %s", material_id)
