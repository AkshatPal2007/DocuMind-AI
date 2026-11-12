from typing import Literal

from pydantic import BaseModel


class SourceChunk(BaseModel):
    content: str
    source: str
    page: int | None = None
    score: float


class QueryMetadata(BaseModel):
    retrieval: Literal["hybrid", "lexical", "lexical_fallback"]
    retrieved_chunks: int
    retrieval_ms: float
    embedding_calls: int = 0
    generation_calls: int = 0
    generation_ms: float | None = None
    verification_ms: float | None = None
    grounded: bool = False
    status: Literal["verified_excerpts", "abstained", "invalid_selection", "retrieval_only"] = "abstained"
    model: str | None = None


class ChatResponse(BaseModel):
    question: str
    answer: str
    sources: list[SourceChunk]
    metadata: QueryMetadata


class QueryResponse(BaseModel):
    query: str
    results: list[SourceChunk]
    metadata: QueryMetadata
