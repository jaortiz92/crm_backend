"""
External References API (BE-EXTERNAL-API, spec backend.03_00 §4.3)

Modulo reference bajo /external/v1/references: SOLO-LECTURA
(adaptador explicito D9). Catalogo de producto: reutiliza el CRUD
existente del CRM interno (get_references / get_reference y el
schema Reference) sin duplicar logica; paginacion obligatoria
limit<=100 (NFR-S3).

Patron D9 sobre el router interno /reference: SOLO se exponen el
listado paginado y el detalle por id. Los endpoints de plantillas
Excel (/template, /template-delete) y los bulk upload/delete
(/upload, /delete-bulk — pandas/openpyxl + multipart) NO se montan
en la superficie externa: el consumidor first-party crea/actualiza
recurso por recurso con POST/PUT internos via su propio JWT cuando
necesite escritura.
"""

# Python
from typing import List

# FastAPI
from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

# App
from app.schemas import Reference
from app import get_db
from app.core.externalAuth import require_scope
import app.crud as crud
from app.api.utils import Exceptions

router = APIRouter()


@router.get("", response_model=List[Reference])
def get_references(
    limit: int = Query(20, ge=1, le=100),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
    key=Depends(require_scope("reference")),
):
    """
    List references (external, spec §4.3 — scope reference=read)

    Paginated: limit 1..100 (NFR-S3 forbids mass dumps), offset.
    401/403/429 per the external error contract (§4.4).
    """
    return crud.get_references(db, skip=offset, limit=limit)


@router.get("/{id_reference}", response_model=Reference)
def get_reference_by_id(
    id_reference: int,
    db: Session = Depends(get_db),
    key=Depends(require_scope("reference")),
):
    """
    Show a reference (external — scope reference=read). 404 with
    the CRM style when the row does not exist.
    """
    db_reference = crud.get_reference(db, id_reference)
    if db_reference is None:
        Exceptions.register_not_found("Reference", id_reference)
    return db_reference
