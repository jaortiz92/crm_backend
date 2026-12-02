"""
External Order Details API (BE-EXTERNAL-API, spec backend.03_00 §4.3)

Modulo orderDetail bajo /external/v1/orderDetails (adaptador
explicito D9): GET lista/detalle (read) + POST/PUT (write —
edicion habilitada 2026-12-02). Refleja EXACTAMENTE la forma
interna del router /order_detail: listado GLOBAL paginado con
skip/limit (el interno no expone un listado por padre) y detalle
por id. Reutiliza get_order_details / get_order_detail_by_id /
create_order_detail / update_order_detail y los schemas
OrderDetail/OrderDetailCreate sin duplicar logica; paginacion
obligatoria limit<=100 (NFR-S3).

NO se monta el upload de archivo del interno (/file/... con pandas
+ multipart) ni las agregaciones by_brand/by_description/by_size:
solo lista + detalle + POST/PUT por recurso (patron D9).

crud.create_order_detail NO valida FKs ni computa valores
(id_order, id_brand y los totals viajan como vienen en el
OrderDetailCreate; es el contrato interno exacto, §6.7): los
handlers externos replican fielmente el interno, que devuelve la
fila creada/actualizada tal cual.
"""

# Python
from typing import List

# FastAPI
from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

# App
from app.schemas import OrderDetail, OrderDetailCreate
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


@router.post("", response_model=OrderDetail)
def create_order_detail(
    order_detail: OrderDetailCreate,
    db: Session = Depends(get_db),
    key=Depends(require_scope("orderDetail", write=True)),
):
    """
    Create an order detail (external — scope orderDetail=write,
    spec §4.3).

    Reuses the internal create_order_detail (same OrderDetailCreate
    validation, §6.7); behaves exactly like the internal POST
    /order_detail/. The CRUD does NOT validate foreign keys nor
    computes values: id_order, id_brand and the totals travel as
    provided (internal contract preserved).
    """
    return crud.create_order_detail(db, order_detail)


@router.put("/{id_order_detail}", response_model=OrderDetail)
def update_order_detail(
    id_order_detail: int,
    order_detail: OrderDetailCreate,
    db: Session = Depends(get_db),
    key=Depends(require_scope("orderDetail", write=True)),
):
    """
    Update an order detail (external — scope orderDetail=write,
    §4.3).

    Full-replacement PUT with the internal OrderDetailCreate schema
    and update_order_detail CRUD (same contract as PUT
    /order_detail/{id_order_detail}). 404 with the CRM style when
    the row does not exist. The CRUD does NOT validate arithmetic
    consistency: the consumer sends the totals it wants stored
    (internal contract preserved).
    """
    db_order_detail = crud.update_order_detail(
        db, id_order_detail, order_detail)
    if db_order_detail is None:
        Exceptions.register_not_found("Order Detail", id_order_detail)
    return db_order_detail
