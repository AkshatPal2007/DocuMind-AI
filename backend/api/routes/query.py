from fastapi import APIRouter, Depends, Request

from backend.api.deps import Session, get_current_user
from backend.schemas.request import QueryRequest
from backend.schemas.response import QueryResponse
from backend.services.llm_service import retrieve

router = APIRouter()


@router.post("/query", response_model=QueryResponse)
async def query_docs(req: QueryRequest, request: Request, session: Session = Depends(get_current_user)):
    state = request.app.state
    sources, metadata = await retrieve(state.store, state.provider.for_user(state.store, session.user_id), session,
                                       req.query, req.k, req.file_name, req.deep)
    metadata.status = "retrieval_only"
    return QueryResponse(query=req.query, results=sources, metadata=metadata)
