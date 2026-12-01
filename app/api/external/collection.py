"""
External Collections API (BE-EXTERNAL-API, spec backend.03_00 §4.3)

Modulo collection bajo /external/v1/collections: SOLO-LECTURA
(adaptador explicito D9). Catalogo simple: reutiliza el CRUD
existente del CRM interno (get_collections / get_collection_by_id y
el schema Collection) sin duplicar logica; paginacion obligatoria
limit<=100 (NFR-S3).
"""

# Python
from typing import List

# FastAPI
from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

# App
from app.schemas import Collection
from app import get_db
from app.core.externalAuth import require_scope
import app.crud as crud
from app.api.utils import Exceptions

router = APIRouter()


@router.get("", response_model=List[Collection])
def get_collections(
    limit: int = Query(20, ge=1, le=100),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
    key=Depends(require_scope("collection")),
):
    """
    List collections (external, spec §4.3 — scope collection=read)

    Paginated: limit 1..100 (NFR-S3), offset.
    401/403/429 per the external error contract (§4.4).
    """
    return crud.get_collections(db, skip=offset, limit=limit)


@router.get("/{id_collection}", response_model=Collection)
def get_collection_by_id(
    id_collection: int,
    db: Session = Depends(get_db),
    key=Depends(require_scope("collection")),
):
    """
    Show a collection (external — scope collection=read). 404 with
    the CRM style when the row does not exist.
    """
    db_collection = crud.get_collection_by_id(db, id_collection)
    if db_collection is None:
        Exceptions.register_not_found("Collection", id_collection)
    return db_collection
