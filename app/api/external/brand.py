"""
External Brands API (BE-EXTERNAL-API, spec backend.03_00 §4.3)

Modulo brand bajo /external/v1/brands: SOLO-LECTURA de referencia
(§9 Fase 1). Reutiliza el CRUD existente del CRM interno
(get_brands / get_brand_by_id y los schemas Brand) sin duplicar
logica; paginacion obligatoria limit<=100 (NFR-S3).
"""

# Python
from typing import List

# FastAPI
from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

# App
from app.schemas import Brand
from app import get_db
from app.core.externalAuth import require_scope
import app.crud as crud
from app.api.utils import Exceptions

router = APIRouter()


@router.get("", response_model=List[Brand])
def get_brands(
    limit: int = Query(20, ge=1, le=100),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
    key=Depends(require_scope("brand")),
):
    """
    List brands (external, spec §4.3 — scope brand=read)

    Paginated: limit 1..100 (NFR-S3), offset.
    401/403/429 per the external error contract (§4.4).
    """
    return crud.get_brands(db, skip=offset, limit=limit)


@router.get("/{id_brand}", response_model=Brand)
def get_brand_by_id(
    id_brand: int,
    db: Session = Depends(get_db),
    key=Depends(require_scope("brand")),
):
    """
    Show a brand (external — scope brand=read). 404 with the CRM
    style when the row does not exist.
    """
    db_brand = crud.get_brand_by_id(db, id_brand)
    if db_brand is None:
        Exceptions.register_not_found("Brand", id_brand)
    return db_brand
