"""
External Invoice Details API (BE-EXTERNAL-API, spec backend.03_00 §4.3)

Modulo invoiceDetail bajo /external/v1/invoiceDetails: SOLO-LECTURA
(adaptador explicito D9). Refleja EXACTAMENTE la forma interna del
router /invoice_detail: listado GLOBAL paginado con skip/limit (el
interno no expone un listado por padre) y detalle por id. Reutiliza
get_invoice_details / get_invoice_detail_by_id y el schema
InvoiceDetail sin duplicar logica; paginacion obligatoria
limit<=100 (NFR-S3).
"""

# Python
from typing import List

# FastAPI
from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

# App
from app.schemas import InvoiceDetail
from app import get_db
from app.core.externalAuth import require_scope
import app.crud as crud
from app.api.utils import Exceptions

router = APIRouter()


@router.get("", response_model=List[InvoiceDetail])
def get_invoice_details(
    limit: int = Query(20, ge=1, le=100),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
    key=Depends(require_scope("invoiceDetail")),
):
    """
    List invoice details (external, spec §4.3 — scope
    invoiceDetail=read)

    Same global listing shape as the internal GET /invoice_detail/
    (skip/limit), paginated: limit 1..100 (NFR-S3 forbids mass
    dumps), offset. 401/403/429 per the external error contract
    (§4.4).
    """
    return crud.get_invoice_details(db, skip=offset, limit=limit)


@router.get("/{id_invoice_detail}", response_model=InvoiceDetail)
def get_invoice_detail_by_id(
    id_invoice_detail: int,
    db: Session = Depends(get_db),
    key=Depends(require_scope("invoiceDetail")),
):
    """
    Show an invoice detail (external — scope invoiceDetail=read).
    404 with the CRM style when the row does not exist.
    """
    db_invoice_detail = crud.get_invoice_detail_by_id(db, id_invoice_detail)
    if db_invoice_detail is None:
        Exceptions.register_not_found("Invoice Detail", id_invoice_detail)
    return db_invoice_detail
