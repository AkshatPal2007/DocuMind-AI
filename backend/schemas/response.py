from typing import Literal

from pydantic import BaseModel, Field


class SourceChunk(BaseModel):
    content: str
    source: str
    page: int | None = None
    page_end: int | None = None
    # Character ranges in the assembled passage, used to narrow excerpt citations.
    page_spans: list[tuple[int, int, int]] = Field(default_factory=list, exclude=True)
    score: float


class QueryMetadata(BaseModel):
    retrieval: Literal["hybrid", "lexical", "lexical_fallback"]
    retrieved_chunks: int
    retrieval_ms: float
    embedding_calls: int = 0
    generation_calls: int = 0
    reserved_micro_usd: int = 0
    input_tokens: int | None = None
    output_tokens: int | None = None
    thinking_tokens: int | None = None
    fallback: str | None = None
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
