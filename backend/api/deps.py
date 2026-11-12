import asyncio
from dataclasses import dataclass
from time import monotonic
from uuid import UUID

import httpx
import jwt
from fastapi import Depends, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from backend.core.config import settings
from backend.services.db_service import DocumentStore

security = HTTPBearer(auto_error=False)


@dataclass(frozen=True)
class Session:
    user_id: str
    token: str


class AuthVerifier:
    def __init__(self, client: httpx.AsyncClient):
        self.client = client
        self.keys = {}
        self.refresh_after = 0.0
        self.refresh_on_miss_after = 0.0
        self.lock = asyncio.Lock()

    def has_fresh_keys(self, key_id):
        now = monotonic()
        return now < self.refresh_after and (key_id in self.keys or now < self.refresh_on_miss_after)

    async def signing_keys(self, issuer, key_id):
        if self.has_fresh_keys(key_id):
            return self.keys
        async with self.lock:
            if self.has_fresh_keys(key_id):
                return self.keys
            response = await self.client.get(f"{issuer}/.well-known/jwks.json")
            response.raise_for_status()
            self.keys = {key["kid"]: key for key in response.json()["keys"]}
            now = monotonic()
            self.refresh_after = now + 600
            self.refresh_on_miss_after = now + 30
        return self.keys

    async def verify(self, token):
        if not settings.SUPABASE_URL or not settings.SUPABASE_PUBLISHABLE_KEY:
            raise HTTPException(503, "Authentication is not configured.")

        issuer = f"{settings.SUPABASE_URL}/auth/v1"
        try:
            header = jwt.get_unverified_header(token)
            algorithm = header.get("alg")
            if algorithm == "HS256":
                response = await self.client.get(f"{issuer}/user", headers={
                    "apikey": settings.SUPABASE_PUBLISHABLE_KEY,
                    "Authorization": f"Bearer {token}",
                })
                response.raise_for_status()
                user_id = response.json()["id"]
            elif algorithm in {"RS256", "ES256"} and isinstance(header.get("kid"), str):
                keys = await self.signing_keys(issuer, header["kid"])
                key = jwt.PyJWK.from_dict(keys[header["kid"]])
                if algorithm != key.algorithm_name:
                    raise ValueError("Unexpected signing algorithm.")
                claims = jwt.decode(
                    token, key.key, algorithms=[algorithm], audience="authenticated", issuer=issuer,
                    options={"require": ["exp", "sub", "iat"]},
                )
                if claims.get("role") != "authenticated":
                    raise ValueError("Unexpected token role.")
                user_id = claims["sub"]
            else:
                raise ValueError("Unsupported token signature.")
            return Session(str(UUID(user_id)), token)
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code not in {400, 401, 403}:
                raise HTTPException(503, "Authentication is temporarily unavailable.") from None
        except httpx.RequestError:
            raise HTTPException(503, "Authentication is temporarily unavailable.") from None
        except (jwt.PyJWTError, ValueError, TypeError, KeyError):
            pass
        raise invalid_session()


def invalid_session():
    return HTTPException(401, "Sign in to continue.", headers={"WWW-Authenticate": "Bearer"})


async def get_current_user(
    request: Request, credentials: HTTPAuthorizationCredentials | None = Depends(security)
) -> Session:
    if credentials is None or len(credentials.credentials) > 8192:
        raise invalid_session()
    return await request.app.state.auth.verify(credentials.credentials)


def get_store(request: Request) -> DocumentStore:
    return request.app.state.store
