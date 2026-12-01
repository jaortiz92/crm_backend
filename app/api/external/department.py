"""
External Departments API (BE-EXTERNAL-API, spec backend.03_00 §4.3)

Modulo department bajo /external/v1/departments: SOLO-LECTURA
(adaptador explicito D9). Catalogo simple: reutiliza el CRUD
existente del CRM interno (get_departments / get_department_by_id y
el schema Department) sin duplicar logica; paginacion obligatoria
limit<=100 (NFR-S3).
"""

# Python
from typing import List

# FastAPI
from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

# App
from app.schemas import Department
from app import get_db
from app.core.externalAuth import require_scope
import app.crud as crud
from app.api.utils import Exceptions

router = APIRouter()


@router.get("", response_model=List[Department])
def get_departments(
    limit: int = Query(20, ge=1, le=100),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
    key=Depends(require_scope("department")),
):
    """
    List departments (external, spec §4.3 — scope department=read)

    Paginated: limit 1..100 (NFR-S3), offset.
    401/403/429 per the external error contract (§4.4).
    """
    return crud.get_departments(db, skip=offset, limit=limit)


@router.get("/{id_department}", response_model=Department)
def get_department_by_id(
    id_department: int,
    db: Session = Depends(get_db),
    key=Depends(require_scope("department")),
):
    """
    Show a department (external — scope department=read). 404 with
    the CRM style when the row does not exist.
    """
    db_department = crud.get_department_by_id(db, id_department)
    if db_department is None:
        Exceptions.register_not_found("Department", id_department)
    return db_department
