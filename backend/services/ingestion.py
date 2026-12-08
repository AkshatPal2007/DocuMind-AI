import asyncio
import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path
from time import perf_counter

from fastapi import HTTPException, UploadFile

from backend.core.config import settings
from backend.core.limits import MAX_UPLOAD_BYTES
from backend.core.logger import get_logger
from backend.services.db_service import vector_text
from backend.services.llm_provider import ProviderError

logger = get_logger(__name__)
ALLOWED_TYPES = {".pdf", ".txt", ".docx", ".csv"}


def run_parser(data, extension):
    environment = {
        name: os.environ[name]
        for name in ("SYSTEMROOT", "WINDIR", "TEMP", "TMP", "TMPDIR")
        if name in os.environ
    }
    try:
        process = subprocess.run(
            [sys.executable, "-m", "backend.utils.pdf_parser", extension],
            input=data, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            timeout=18, check=True, env=environment,
        )
        return json.loads(process.stdout)
    except (subprocess.SubprocessError, ValueError):
        raise HTTPException(422, "The file could not be parsed within the demo limits.") from None


async def ingest_document(store, provider, session, file: UploadFile, semantic=False):
    filename = file.filename or ""
    extension = Path(filename).suffix.lower()
    if (
        not 1 <= len(filename) <= 255
        or "/" in filename or "\\" in filename or any(ord(char) < 32 for char in filename)
        or extension not in ALLOWED_TYPES
    ):
        raise HTTPException(400, "Upload a PDF, TXT, CSV, or DOCX with a valid filename.")

    content = await file.read(MAX_UPLOAD_BYTES + 1)
    await file.close()
    if not content:
        raise HTTPException(422, "The file is empty.")
    if len(content) > MAX_UPLOAD_BYTES:
        raise HTTPException(413, "Upload a file smaller than 5 MiB.")
    content_hash = hashlib.sha256(content).hexdigest()
    model = settings.EMBEDDING_MODEL if semantic and settings.GEMINI_API_KEY else None
    existing = await store.find_file(session.token, filename)
    if (existing and existing["content_hash"] == content_hash and existing["index_version"] == 2
            and (model is None or existing["embedding_model"] == model)):
        return {"message": "Already indexed", "id": existing["id"], "chunks": existing["chunks"]}

    await store.take_upload_budget(session.user_id)
    started = perf_counter()
    parsed = await asyncio.to_thread(run_parser, content, extension)
    if "error" in parsed:
        raise HTTPException(422, parsed["error"])

    chunks = parsed["chunks"]
    document_id = await store.put_document(
        p_user_id=session.user_id, p_file_name=filename, p_hash=content_hash,
        p_size=len(content), p_pages=parsed["pages"], p_model=None, p_chunks=chunks,
    )
    provider = provider.for_user(store, session.user_id)
    message = "Indexed for keyword search"
    if model:
        try:
            vectors = await provider.embed_document([chunk["content"] for chunk in chunks], filename)
            attached = await store.attach_embeddings(
                p_user_id=session.user_id, p_document_id=document_id, p_hash=content_hash,
                p_model=model, p_vectors=[vector_text(vector) for vector in vectors],
            )
            if not attached:
                raise HTTPException(409, "The document changed during indexing. Check the current version.")
            message = "Indexed for keyword and semantic search"
        except ProviderError:
            message = "Indexed for keyword search. Semantic indexing is unavailable."
    logger.info("Document indexed", extra={
        "chunks": len(chunks), "bytes": len(content), "duration_ms": round((perf_counter() - started) * 1000, 1),
    })
    return {"message": message, "id": document_id, "chunks": len(chunks),
            "embedding_calls": provider.calls["embedding"], "reserved_micro_usd": provider.reserved}
