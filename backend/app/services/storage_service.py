"""Private Supabase Storage service for patient import files."""

from urllib.parse import quote

import httpx
from fastapi import HTTPException

from app.core.config import settings


class SupabaseStorageService:
    """Access the private import bucket using the backend-only Supabase secret key."""

    def __init__(self):
        self.base_url = f"{settings.supabase_url.rstrip('/')}/storage/v1/object"
        self.bucket = quote(settings.supabase_import_bucket, safe="")
        self.key = settings.supabase_secret_key.get_secret_value()

    def _url(self, storage_key: str) -> str:
        return f"{self.base_url}/{self.bucket}/{quote(storage_key, safe='/')}"

    def _headers(self) -> dict[str, str]:
        return {"apikey": self.key, "Authorization": f"Bearer {self.key}"}

    async def upload_import(self, storage_key: str, data: bytes) -> None:
        headers = {**self._headers(), "Content-Type": "text/csv", "x-upsert": "false"}
        try:
            async with httpx.AsyncClient(timeout=60) as client:
                response = await client.post(self._url(storage_key), headers=headers, content=data)
        except httpx.RequestError as exc:
            raise HTTPException(status_code=503, detail="Supabase Storage is temporarily unavailable.") from exc
        if not response.is_success:
            raise HTTPException(status_code=502, detail="Could not store the patient import file in Supabase Storage.")

    async def download_import(self, storage_key: str) -> bytes:
        try:
            async with httpx.AsyncClient(timeout=60) as client:
                response = await client.get(self._url(storage_key), headers=self._headers())
        except httpx.RequestError as exc:
            raise HTTPException(status_code=503, detail="Supabase Storage is temporarily unavailable.") from exc
        if response.status_code == 404:
            raise HTTPException(status_code=410, detail="The stored import file is no longer available.")
        if not response.is_success:
            raise HTTPException(status_code=502, detail="Could not read the patient import file from Supabase Storage.")
        return response.content

    async def delete_import(self, storage_key: str) -> None:
        try:
            async with httpx.AsyncClient(timeout=60) as client:
                response = await client.delete(self._url(storage_key), headers=self._headers())
        except httpx.RequestError as exc:
            raise HTTPException(status_code=503, detail="Supabase Storage is temporarily unavailable.") from exc
        if response.status_code not in {200, 204, 404}:
            raise HTTPException(status_code=502, detail="Could not remove the patient import file from Supabase Storage.")
