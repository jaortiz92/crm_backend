"""
External Invoices API (BE-EXTERNAL-API, spec backend.03_00 §4.3)

Modulo invoice bajo /external/v1/invoices: SOLO-LECTURA (adaptador
explicito D9). Reutiliza el CRUD existente del CRM interno
(get_invoices / get_invoice_by_id y el schema Invoice) sin duplicar
logica; paginacion obligatoria limit<=100 (NFR-S3).

El listado interno depende del usuario del CRM, pero la credencial
externa es de servicio (D2): se reusa la rama sin filtro de
get_invoices pasando id_user=None y el access_type de acceso total
("all" — Constants.ROLES[FULL_ACCESS], mismo listado que ve hoy
cualquier rol full-access; mismo tratamiento que el listado de
customers en external/customer.py).
"""

# Python
from typing import List

# FastAPI
from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

# App
from app.schemas import Invoice
from app import get_db
from app.core.externalAuth import require_scope
import app.crud as crud
from app.api.utils import Exceptions

router = APIRouter()

# access_type cuyo Constants.get_auth_to_customers responde ALL:
# listado completo sin filtro por vendedor (credencial de servicio).
_FULL_ACCESS_TYPE = "all"


@router.get("", response_model=List[Invoice])
def get_invoices(
    limit: int = Query(20, ge=1, le=100),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
    key=Depends(require_scope("invoice")),
):
    """
    List invoices (external, spec §4.3 — scope invoice=read)

    Paginated: limit 1..100 (NFR-S3 forbids mass dumps), offset.
    401/403/429 per the external error contract (§4.4).
    """
    return crud.get_invoices(
        db, None, _FULL_ACCESS_TYPE, skip=offset, limit=limit
    )


@router.get("/{id_invoice}", response_model=Invoice)
def get_invoice_by_id(
    id_invoice: int,
    db: Session = Depends(get_db),
    key=Depends(require_scope("invoice")),
):
    """
    Show an invoice (external — scope invoice=read). 404 with the
    CRM style when the row does not exist.
    """
    db_invoice = crud.get_invoice_by_id(db, id_invoice)
    if db_invoice is None:
        Exceptions.register_not_found("Invoice", id_invoice)
    return db_invoice
