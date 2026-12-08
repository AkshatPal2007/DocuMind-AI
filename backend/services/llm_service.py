from time import perf_counter

from fastapi import HTTPException

from backend.core.config import settings
from backend.core.logger import get_logger
from backend.schemas.response import ChatResponse, QueryMetadata
from backend.services.evidence import covers_identifiers, evidence_windows, identifiers, passage_parts, selected_excerpts
from backend.services.llm_provider import ProviderError, SpendLimit, resolve_model

logger = get_logger(__name__)
MAX_CONTEXT_CHARS = 12_000
ABSTENTION = "I couldn't find sufficient evidence in the uploaded documents."


def elapsed_ms(start):
    return round((perf_counter() - start) * 1000, 1)


async def retrieve(store, provider, session, question, k, file_name, deep=False):
    start = perf_counter()
    embedding_model = settings.EMBEDDING_MODEL if settings.GEMINI_API_KEY else None
    scope = await store.prepare_query(session.user_id, file_name, embedding_model)
    metrics = QueryMetadata(retrieval="lexical", retrieved_chunks=0, retrieval_ms=0)
    if not scope["has_documents"]:
        metrics.retrieval_ms = elapsed_ms(start)
        return [], metrics

    embedding = None
    if deep and scope["has_embeddings"] and embedding_model:
        try:
            embedding, _ = await provider.embed_query(session.user_id, question)
            metrics.retrieval = "hybrid"
        except ProviderError as exc:
            metrics.fallback = "spend_limit" if isinstance(exc, SpendLimit) else "embedding_unavailable"
            metrics.retrieval = "lexical_fallback"
            logger.warning("Query embedding unavailable")
    rows = await store.search(
        session.token, question, k, file_name, embedding, embedding_model if embedding is not None else None,
        query_anchors(question)[:8],
    )
    sources = evidence_windows(rows, MAX_CONTEXT_CHARS)
    metrics.embedding_calls = provider.calls["embedding"]
    metrics.reserved_micro_usd = provider.reserved
    for field, value in provider.usage.items():
        setattr(metrics, field, value)
    metrics.retrieved_chunks = len(sources)
    metrics.retrieval_ms = elapsed_ms(start)
    return sources, metrics


def query_anchors(question):
    return sorted(identifiers(question, in_question=True))


async def answer_question(store, provider, session, request):
    provider = provider.for_user(store, session.user_id)
    deep = request.deep or bool(request.model)
    try:
        model = resolve_model(request.model) if deep else None
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from None
    candidates, metrics = await retrieve(
        store, provider, session, request.question, request.k, request.file_name, deep,
    )
    required = query_anchors(request.question)
    excerpts = []
    answer = ABSTENTION
    supported = candidates and covers_identifiers(candidates, required)
    if supported and model is None:
        metrics.status = "retrieval_only"
        answer = "Retrieved passages"
        excerpts = candidates
    elif supported:
        passages = [passage_parts(candidate) for candidate in candidates]
        selection_started = perf_counter()
        metrics.model = model.id
        try:
            raw = await provider.select(model, request.question, passages, request.temperature)
        except ProviderError as exc:
            metrics.fallback = "spend_limit" if isinstance(exc, SpendLimit) else "selector_unavailable"
            metrics.status = "retrieval_only"
            answer = "Retrieved passages"
            excerpts = candidates
        else:
            start = perf_counter()
            selection = selected_excerpts(raw, passages)
            covered = selection and covers_identifiers(selection, required)
            metrics.verification_ms = elapsed_ms(start)
            if covered:
                excerpts = selection
                metrics.status = "verified_excerpts"
                metrics.grounded = True
                answer = "Source excerpts"
            elif selection is None:
                metrics.status = "invalid_selection"
                answer = "I couldn't verify the evidence for this answer."
        metrics.generation_ms = elapsed_ms(selection_started)
        metrics.generation_calls = provider.calls["generation"]
        metrics.reserved_micro_usd = provider.reserved
        for field, value in provider.usage.items():
            setattr(metrics, field, value)
    cited_text = "".join(
        f"\n\n{source.content} [Source {index}]" for index, source in enumerate(excerpts, 1)
    )
    logger.info("Document question completed", extra=metrics.model_dump())
    return ChatResponse(
        question=request.question,
        answer=answer + cited_text,
        sources=excerpts,
        metadata=metrics,
    )
