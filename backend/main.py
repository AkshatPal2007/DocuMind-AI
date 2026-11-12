import asyncio
from contextlib import asynccontextmanager

import httpx
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from starlette.datastructures import Headers

from backend.api.deps import AuthVerifier
from backend.api.routes import chat, files, query, upload
from backend.core.config import settings
from backend.core.limits import MAX_UPLOAD_BYTES
from backend.services.db_service import DocumentStore
from backend.services.llm_provider import ModelProvider


class RequestLimits:
    """Cap in-flight expensive requests and bound request bodies before parsing."""

    def __init__(self, app):
        self.app = app
        self.uploads = asyncio.Semaphore(1)
        self.queries = asyncio.Semaphore(4)

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope["method"] != "POST":
            await self.app(scope, receive, send)
            return

        upload_request = scope["path"] == "/api/upload"
        slot = self.uploads if upload_request else self.queries
        limit = MAX_UPLOAD_BYTES + 64 * 1024 if upload_request else 24 * 1024
        length = Headers(scope=scope).get("content-length", "0")
        if not length.isascii() or not length.isdecimal() or len(length) > 12 or int(length) > limit:
            await JSONResponse({"detail": "Request body is too large."}, status_code=413)(scope, receive, send)
            return
        if slot.locked():
            await JSONResponse(
                {"detail": "The demo is busy. Try again shortly."}, status_code=429, headers={"Retry-After": "3"},
            )(scope, receive, send)
            return

        received = 0
        body_deadline = asyncio.get_running_loop().time() + 20

        async def bounded_receive():
            nonlocal received
            try:
                async with asyncio.timeout_at(body_deadline):
                    message = await receive()
            except TimeoutError:
                raise HTTPException(408, "Request upload timed out.") from None
            received += len(message.get("body", b""))
            if received > limit:
                raise HTTPException(413, "Request body is too large.")
            return message

        async with slot:
            await self.app(scope, bounded_receive, send)


@asynccontextmanager
async def lifespan(app):
    async with httpx.AsyncClient(
        timeout=httpx.Timeout(12, connect=4),
        limits=httpx.Limits(max_connections=16, max_keepalive_connections=8),
    ) as client:
        app.state.auth = AuthVerifier(client)
        app.state.store = DocumentStore(client)
        app.state.provider = ModelProvider(client)
        yield


app = FastAPI(title="DocuMind API", lifespan=lifespan)
app.add_middleware(RequestLimits)
app.add_middleware(
    CORSMiddleware, allow_origins=settings.CORS_ORIGINS,
    allow_methods=["GET", "POST", "DELETE"], allow_headers=["Authorization", "Content-Type"],
)

for route in (upload, chat, query, files):
    app.include_router(route.router, prefix="/api")


@app.get("/")
@app.get("/healthz")
async def health():
    return {"status": "ok"}
