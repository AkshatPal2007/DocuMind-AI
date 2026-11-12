from fastapi import APIRouter, Depends, Path

from backend.api.deps import Session, get_current_user, get_store
from backend.services.db_service import DocumentStore

router = APIRouter()


@router.get("/files")
async def list_files(
    session: Session = Depends(get_current_user), store: DocumentStore = Depends(get_store),
):
    return {"files": await store.list_files(session.token)}


@router.delete("/files/{file_name}")
async def delete_file(
    file_name: str = Path(min_length=1, max_length=255),
    session: Session = Depends(get_current_user), store: DocumentStore = Depends(get_store),
):
    await store.delete_file(session.user_id, file_name)
    return {"message": "File deleted successfully"}
