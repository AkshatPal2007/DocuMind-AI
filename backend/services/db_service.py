import httpx
from fastapi import HTTPException

from backend.core.config import settings
from backend.core.logger import get_logger

logger = get_logger(__name__)


class DocumentStore:
    def __init__(self, client: httpx.AsyncClient):
        self.client = client

    async def request(self, method, path, *, token=None, **kwargs):
        key = settings.SUPABASE_PUBLISHABLE_KEY if token else settings.SUPABASE_KEY
        if not settings.SUPABASE_URL or not key:
            raise HTTPException(503, "Document storage is not configured.")

        headers = {"apikey": key}
        if token:
            headers["Authorization"] = f"Bearer {token}"
        # Supabase's legacy service_role key is a JWT. New secret keys use apikey.
        elif not key.startswith("sb_secret_"):
            headers["Authorization"] = f"Bearer {key}"

        try:
            response = await self.client.request(
                method, f"{settings.SUPABASE_URL}/rest/v1/{path}",
                headers=headers, **kwargs
            )
        except httpx.RequestError:
            raise HTTPException(503, "Document storage is temporarily unavailable.") from None

        if response.status_code == 429:
            raise HTTPException(429, "Document storage capacity or request limit reached.")
        if response.status_code == 401 and token:
            raise HTTPException(401, "Your session has expired.")
        if not response.is_success:
            logger.error("Supabase request failed", extra={"operation": path, "status": response.status_code})
            raise HTTPException(503, "Document storage is temporarily unavailable.")
        return response.json() if response.content else None

    async def list_files(self, token):
        return await self.request(
            "GET", "rag_documents", token=token,
            params={"select": "id,file_name,size,pages,chunks,created_at", "order": "created_at.desc"},
        )

    async def find_file(self, token, file_name):
        rows = await self.request(
            "GET", "rag_documents", token=token, params={
                "select": "id,content_hash,embedding_model,index_version,chunks",
                "file_name": f"eq.{file_name}", "limit": 1,
            },
        )
        return rows[0] if rows else None

    async def delete_file(self, user_id, file_name):
        await self.request(
            "DELETE", "rag_documents",
            params={"user_id": f"eq.{user_id}", "file_name": f"eq.{file_name}"},
        )

    async def search(self, token, query, k, file_name, embedding, embedding_model, anchors):
        return await self.request(
            "POST", "rpc/rag_search_windows", token=token, json={
                "p_query": query,
                "p_embedding": vector_text(embedding),
                "p_embedding_model": embedding_model,
                "p_file_name": file_name,
                "p_count": k,
                "p_anchors": anchors,
            },
        )

    async def put_document(self, **document):
        return await self.request("POST", "rpc/rag_put_document", json=document)

    async def attach_embeddings(self, **document):
        return await self.request("POST", "rpc/rag_attach_embeddings", json=document)

    async def reserve_spend(self, user_id, amount):
        if not 0 < amount <= min(settings.SPEND_USER_MICRO_USD, settings.SPEND_GLOBAL_MICRO_USD, 2_147_483_647):
            return False
        return await self.request("POST", "rpc/rag_reserve_spend", json={
            "p_user_id": user_id, "p_amount": amount,
            "p_user_limit": min(settings.SPEND_USER_MICRO_USD, 2_147_483_647),
            "p_global_limit": min(settings.SPEND_GLOBAL_MICRO_USD, 2_147_483_647),
        }) is True

    async def prepare_query(self, user_id, file_name, embedding_model):
        scope = await self.request("POST", "rpc/rag_prepare_query", json={
            "p_user_id": user_id, "p_file_name": file_name, "p_embedding_model": embedding_model,
            "p_user_limit": settings.QUERIES_PER_USER, "p_global_limit": settings.QUERIES_GLOBAL,
        })
        if scope["allowed"] is not True:
            raise quota_exhausted()
        return scope

    async def take_upload_budget(self, user_id):
        allowed = await self.request("POST", "rpc/rag_take_budget", json={
            "p_user_id": user_id, "p_operation": "upload",
            "p_user_limit": settings.UPLOADS_PER_USER, "p_global_limit": settings.UPLOADS_GLOBAL,
        })
        if allowed is not True:
            raise quota_exhausted()


def quota_exhausted():
    return HTTPException(429, "Today's demo quota is exhausted. Try again after midnight UTC.")


def vector_text(vector):
    if vector is None:
        return None
    return "[" + ",".join(format(value, ".8g") for value in vector) + "]"
