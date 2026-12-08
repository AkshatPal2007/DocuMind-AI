from fastapi import APIRouter, Depends, File, Request, UploadFile

from backend.api.deps import Session, get_current_user
from backend.services.ingestion import ingest_document

router = APIRouter()


@router.post("/upload")
async def upload_file(
    request: Request, semantic: bool = False, file: UploadFile = File(...), session: Session = Depends(get_current_user),
):
    state = request.app.state
    return await ingest_document(state.store, state.provider, session, file, semantic)
