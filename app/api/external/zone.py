"""
External Zones API (BE-EXTERNAL-API, spec backend.03_00 §4.3)

Modulo zone bajo /external/v1/zones: SOLO-LECTURA (adaptador
explicito D9). Catalogo simple: reutiliza el CRUD existente del CRM
interno (get_zones / get_zone_by_id y el schema Zone) sin duplicar
logica; paginacion obligatoria limit<=100 (NFR-S3).
"""

# Python
from typing import List

# FastAPI
from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

# App
from app.schemas import Zone
from app import get_db
from app.core.externalAuth import require_scope
import app.crud as crud
from app.api.utils import Exceptions

router = APIRouter()


@router.get("", response_model=List[Zone])
def get_zones(
    limit: int = Query(20, ge=1, le=100),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
    key=Depends(require_scope("zone")),
):
    """
    List zones (external, spec §4.3 — scope zone=read)

    Paginated: limit 1..100 (NFR-S3), offset.
    401/403/429 per the external error contract (§4.4).
    """
    return crud.get_zones(db, skip=offset, limit=limit)


@router.get("/{id_zone}", response_model=Zone)
def get_zone_by_id(
    id_zone: int,
    db: Session = Depends(get_db),
    key=Depends(require_scope("zone")),
):
    """
    Show a zone (external — scope zone=read). 404 with the CRM
    style when the row does not exist.
    """
    db_zone = crud.get_zone_by_id(db, id_zone)
    if db_zone is None:
        Exceptions.register_not_found("Zone", id_zone)
    return db_zone
