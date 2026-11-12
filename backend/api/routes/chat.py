from fastapi import APIRouter, Depends, Request

from backend.api.deps import Session, get_current_user
from backend.schemas.request import ChatRequest
from backend.schemas.response import ChatResponse
from backend.services.llm_provider import get_available_models
from backend.services.llm_service import answer_question

router = APIRouter()


@router.get("/models")
async def list_models():
    return {"models": get_available_models()}


@router.post("/chat", response_model=ChatResponse)
@router.post("/agent-chat", response_model=ChatResponse)
async def chat(req: ChatRequest, request: Request, session: Session = Depends(get_current_user)):
    state = request.app.state
    return await answer_question(state.store, state.provider, session, req)
