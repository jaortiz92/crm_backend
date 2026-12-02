# Python
from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session
from typing import List

# App
from app.schemas import (
    User, ApiKeyCreate, ApiKeyUpdate, ApiKeyOut, ApiKeyCreated
)
from app import get_db
from app.core.auth import get_current_user
from app.core.externalAuth import generate_api_key
import app.crud as crud
from app.api.utils import Exceptions

api_key = APIRouter(
    prefix="/api-keys",
    tags=["API Keys"],
)


@api_key.post("/", response_model=ApiKeyCreated)
def create_api_key(
    api_key: ApiKeyCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    Create an API Key (spec backend.03_00 §4.3, admin con JWT del CRM)

    Generates the raw key (crm_<43 chars>), stores ONLY its SHA-256
    hash + a 12-char prefix, and answers the masked row PLUS the raw
    key in `api_key`. The raw key is shown EXACTLY ONCE (AC-09);
    afterwards it is unrecoverable (rotation = create + revoke, §4.1).
    409 when the key name is already registered.
    """
    if crud.get_api_key_by_name(db, api_key.name) is not None:
        Exceptions.register_already_registered("API Key", api_key.name)
    raw_key, key_prefix, key_hash = generate_api_key()
    db_api_key = crud.create_api_key(
        db, api_key, key_prefix=key_prefix, key_hash=key_hash
    )
    masked = ApiKeyOut.model_validate(db_api_key).model_dump()
    return ApiKeyCreated(**masked, api_key=raw_key)


@api_key.get("/", response_model=List[ApiKeyOut])
def get_api_keys(
    limit: int = Query(20, ge=1, le=100),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    List API Keys (masked, AC-09)

    Paginated (limit<=100, NFR-S3 same contract as the external
    listings). NEVER exposes the raw key nor the hash: only the
    short key_prefix, scopes, rate limit and status.
    """
    return crud.get_api_keys(db, skip=offset, limit=limit)


@api_key.patch("/{id_api_key}", response_model=ApiKeyOut)
def update_api_key(
    id_api_key: int,
    api_key: ApiKeyUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    Update an API Key (spec §4.3)

    Partial PATCH (only the sent fields): scopes, is_active (false
    revokes IMMEDIATELY, AC-06), rate_limit_per_minute or expires_at.
    The name and the key material are NOT editable (§4.1 rotation).
    404 when the key does not exist.
    """
    if crud.get_api_key(db, id_api_key) is None:
        Exceptions.register_not_found("API Key", id_api_key)
    db_api_key = crud.update_api_key(db, id_api_key, api_key)
    return db_api_key


@api_key.delete("/{id_api_key}")
def delete_api_key(
    id_api_key: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    Delete an API Key (definitive revocation, spec §4.3)

    404 when the key does not exist. The external surface denies the
    NEXT request with this key (401: the hash no longer resolves).
    """
    success = crud.delete_api_key(db, id_api_key)
    if not success:
        Exceptions.register_not_found("API Key", id_api_key)
    return {"message": "API Key deleted successfully"}
