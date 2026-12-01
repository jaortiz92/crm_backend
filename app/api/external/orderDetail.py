"""
External Order Details API (BE-EXTERNAL-API, spec backend.03_00 §4.3)

Modulo orderDetail bajo /external/v1/orderDetails: SOLO-LECTURA
(adaptador explicito D9). Refleja EXACTAMENTE la forma interna del
router /order_detail: listado GLOBAL paginado con skip/limit (el
interno no expone un listado por padre) y detalle por id. Reutiliza
get_order_details / get_order_detail_by_id y el schema OrderDetail
sin duplicar logica; paginacion obligatoria limit<=100 (NFR-S3).
"""

# Python
from typing import List

# FastAPI
from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

# App
from app.schemas import OrderDetail
from app import get_db
from app.core.externalAuth import require_scope
import app.crud as crud
from app.api.utils import Exceptions

router = APIRouter()


@router.get("", response_model=List[OrderDetail])
def get_order_details(
    limit: int = Query(20, ge=1, le=100),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
    key=Depends(require_scope("orderDetail")),
):
    """
    List order details (external, spec §4.3 — scope
    orderDetail=read)

    Same global listing shape as the internal GET /order_detail/
    (skip/limit), paginated: limit 1..100 (NFR-S3 forbids mass
    dumps), offset. 401/403/429 per the external error contract
    (§4.4).
    """
    return crud.get_order_details(db, skip=offset, limit=limit)


@router.get("/{id_order_detail}", response_model=OrderDetail)
def get_order_detail_by_id(
    id_order_detail: int,
    db: Session = Depends(get_db),
    key=Depends(require_scope("orderDetail")),
):
    """
    Show an order detail (external — scope orderDetail=read). 404
    with the CRM style when the row does not exist.
    """
    db_order_detail = crud.get_order_detail_by_id(db, id_order_detail)
    if db_order_detail is None:
        Exceptions.register_not_found("Order Detail", id_order_detail)
    return db_order_detail
