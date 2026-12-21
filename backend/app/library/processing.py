"""Checking uploaded files and turning them into searchable text chunks."""

import io
import logging
import re
import zipfile
from xml.etree import ElementTree

from pypdf import PdfReader

from app import embeddings

logger = logging.getLogger(__name__)

MAX_EXTRACTED_TEXT_LENGTH = 250_000
CHUNK_SIZE = 1200
CHUNK_OVERLAP = 160
# Extension -> (stored file type, Content-Type served back).
SUPPORTED_TYPES = {
    ".pdf": ("pdf", "application/pdf"),
    ".docx": (
        "docx",
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ),
    ".png": ("png", "image/png"),
    ".jpg": ("jpg", "image/jpeg"),
    ".jpeg": ("jpeg", "image/jpeg"),
    ".txt": ("txt", "text/plain; charset=utf-8"),
}
TEXT_EXTENSIONS = {".pdf", ".docx", ".txt"}


def clean_filename(filename: str | None) -> str:
    raw_name = (filename or "document").replace("\\", "/").rsplit("/", 1)[-1]
    cleaned = "".join(
        character
        for character in raw_name
        if character.isprintable() and character not in {'"', "/", "\\"}
    ).strip()
    return (cleaned or "document")[:255]


def validate_file_signature(extension: str, content: bytes) -> bool:
    if extension == ".pdf":
        return content.startswith(b"%PDF-")
    if extension == ".docx":
        return content.startswith(b"PK")
    if extension == ".png":
        return content.startswith(b"\x89PNG\r\n\x1a\n")
    if extension in {".jpg", ".jpeg"}:
        return content.startswith(b"\xff\xd8\xff")
    if extension == ".txt":
        try:
            content.decode("utf-8-sig")
        except UnicodeDecodeError:
            return False
        return True
    return False


def extract_document_text(extension: str, content: bytes) -> str:
    if extension == ".txt":
        return content.decode("utf-8-sig")[:MAX_EXTRACTED_TEXT_LENGTH]
    if extension == ".docx":
        with zipfile.ZipFile(io.BytesIO(content)) as archive:
            document_info = archive.getinfo("word/document.xml")
            if document_info.file_size > MAX_EXTRACTED_TEXT_LENGTH * 2:
                raise ValueError("The Word document contains too much text to index.")
            document = ElementTree.fromstring(archive.read(document_info))
        namespace = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
        paragraphs = []
        for paragraph in document.iter(f"{namespace}p"):
            text = "".join(
                node.text or "" for node in paragraph.iter(f"{namespace}t")
            )
            if text.strip():
                paragraphs.append(text)
        return "\n".join(paragraphs)[:MAX_EXTRACTED_TEXT_LENGTH]
    if extension == ".pdf":
        reader = PdfReader(io.BytesIO(content), strict=False)
        if reader.is_encrypted:
            raise ValueError("Password-protected PDFs cannot be indexed.")
        pages = []
        for page in reader.pages[:200]:
            pages.append(page.extract_text() or "")
            if sum(map(len, pages)) >= MAX_EXTRACTED_TEXT_LENGTH:
                break
        return "\n".join(pages)[:MAX_EXTRACTED_TEXT_LENGTH]
    return ""


def split_text_into_chunks(text: str) -> list[str]:
    normalized = re.sub(r"\s+", " ", text).strip()
    chunks = []
    start = 0
    while start < len(normalized):
        end = min(start + CHUNK_SIZE, len(normalized))
        if end < len(normalized):
            boundary = normalized.rfind(" ", start, end)
            if boundary > start + CHUNK_SIZE // 2:
                end = boundary
        chunk = normalized[start:end].strip()
        if chunk:
            chunks.append(chunk)
        if end >= len(normalized):
            break
        start = max(end - CHUNK_OVERLAP, start + 1)
    return chunks


def embed_chunks(chunks: list[str], title: str) -> list[list[float]] | None:
    """Embed a document's chunks, or return None to store them unembedded.

    A failure here must not fail the upload: chunks without an embedding are
    embedded later, the first time the assistant searches their subject.
    """
    if not chunks or not embeddings.is_configured():
        return None
    try:
        return embeddings.embed_texts(chunks, embeddings.DOCUMENT_TASK, title)
    except embeddings.EmbeddingError:
        logger.exception("Could not embed document %r; it will be embedded later.", title)
        return None
