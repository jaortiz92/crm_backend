"""
External Cities API (BE-EXTERNAL-API, spec backend.03_00 §4.3)

Modulo city bajo /external/v1/cities: SOLO-LECTURA (adaptador
explicito D9). Catalogo simple: reutiliza el CRUD existente del CRM
interno (get_cities / get_city_by_id y el schema City) sin duplicar
logica; paginacion obligatoria limit<=100 (NFR-S3).
"""

# Python
from typing import List

# FastAPI
from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

# App
from app.schemas import City
from app import get_db
from app.core.externalAuth import require_scope
import app.crud as crud
from app.api.utils import Exceptions

router = APIRouter()


@router.get("", response_model=List[City])
def get_cities(
    limit: int = Query(20, ge=1, le=100),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
    key=Depends(require_scope("city")),
):
    """
    List cities (external, spec §4.3 — scope city=read)

    Paginated: limit 1..100 (NFR-S3), offset.
    401/403/429 per the external error contract (§4.4).
    """
    return crud.get_cities(db, skip=offset, limit=limit)


@router.get("/{id_city}", response_model=City)
def get_city_by_id(
    id_city: int,
    db: Session = Depends(get_db),
    key=Depends(require_scope("city")),
):
    """
    Show a city (external — scope city=read). 404 with the CRM
    style when the row does not exist.
    """
    db_city = crud.get_city_by_id(db, id_city)
    if db_city is None:
        Exceptions.register_not_found("City", id_city)
    return db_city
