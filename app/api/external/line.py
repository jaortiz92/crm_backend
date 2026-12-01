"""
External Lines API (BE-EXTERNAL-API, spec backend.03_00 §4.3)

Modulo line bajo /external/v1/lines: SOLO-LECTURA (adaptador
explicito D9). Catalogo simple: reutiliza el CRUD existente del CRM
interno (get_lines / get_line_by_id y el schema Line) sin duplicar
logica; paginacion obligatoria limit<=100 (NFR-S3).
"""

# Python
from typing import List

# FastAPI
from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

# App
from app.schemas import Line
from app import get_db
from app.core.externalAuth import require_scope
import app.crud as crud
from app.api.utils import Exceptions

router = APIRouter()


@router.get("", response_model=List[Line])
def get_lines(
    limit: int = Query(20, ge=1, le=100),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
    key=Depends(require_scope("line")),
):
    """
    List lines (external, spec §4.3 — scope line=read)

    Paginated: limit 1..100 (NFR-S3), offset.
    401/403/429 per the external error contract (§4.4).
    """
    return crud.get_lines(db, skip=offset, limit=limit)


@router.get("/{id_line}", response_model=Line)
def get_line_by_id(
    id_line: int,
    db: Session = Depends(get_db),
    key=Depends(require_scope("line")),
):
    """
    Show a line (external — scope line=read). 404 with the CRM
    style when the row does not exist.
    """
    db_line = crud.get_line_by_id(db, id_line)
    if db_line is None:
        Exceptions.register_not_found("Line", id_line)
    return db_line
