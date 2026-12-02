"""
External Orders API (BE-EXTERNAL-API, spec backend.03_00 §4.3)

Modulo order bajo /external/v1/orders (adaptador explicito D9):
GET lista/detalle (read) + POST/PUT (write — edicion habilitada
2026-12-02). Reutiliza el CRUD existente del CRM interno
(get_orders / get_order_by_id / create_order / update_order y los
schemas Order/OrderCreate) sin duplicar logica; paginacion
obligatoria limit<=100 (NFR-S3).

QUIRK DEL CONTRATO (§6.7, contrato interno exacto): OrderCreate
exige `id_order` suministrado por el consumidor (campo requerido
gt=0) — es el mismo schema del POST/PUT interno, no un contrato
externo nuevo; el 409 salta si ese id ya existe. Los handlers
replican EXACTAMENTE el manejo de errores del router interno
(app/api/order.py): dict => 409 ya registrado, list => 404 de FK
(customer_trip/seller), None => 404 de orden.

El listado interno depende del usuario del CRM, pero la credencial
externa es de servicio (D2): se reusa la rama sin filtro de
get_orders pasando id_user=None y el access_type de acceso total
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
from app.schemas import Order, OrderCreate
from app import get_db
from app.core.externalAuth import require_scope
import app.crud as crud
from app.api.utils import Exceptions

router = APIRouter()

# access_type cuyo Constants.get_auth_to_customers responde ALL:
# listado completo sin filtro por vendedor (credencial de servicio).
_FULL_ACCESS_TYPE = "all"


@router.get("", response_model=List[Order])
def get_orders(
    limit: int = Query(20, ge=1, le=100),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
    key=Depends(require_scope("order")),
):
    """
    List orders (external, spec §4.3 — scope order=read)

    Paginated: limit 1..100 (NFR-S3 forbids mass dumps), offset.
    401/403/429 per the external error contract (§4.4).
    """
    return crud.get_orders(
        db, None, _FULL_ACCESS_TYPE, skip=offset, limit=limit
    )


@router.get("/{id_order}", response_model=Order)
def get_order_by_id(
    id_order: int,
    db: Session = Depends(get_db),
    key=Depends(require_scope("order")),
):
    """
    Show an order (external — scope order=read). 404 with the CRM
    style when the row does not exist.
    """
    db_order = crud.get_order_by_id(db, id_order)
    if db_order is None:
        Exceptions.register_not_found("Order", id_order)
    return db_order


@router.post("", response_model=Order)
def create_order(
    order: OrderCreate,
    db: Session = Depends(get_db),
    key=Depends(require_scope("order", write=True)),
):
    """
    Create an order (external — scope order=write, spec §4.3).

    Reuses the internal create_order (same OrderCreate validation,
    §6.7); behaves exactly like the internal POST /order/ (same
    error handling): 409 when the id already exists, 404 when a
    foreign key (customer trip / seller) does not.

    Contract quirk (internal contract preserved): OrderCreate
    REQUIRES id_order supplied by the consumer (gt=0).
    """
    db_order = crud.create_order(db, order)
    if isinstance(db_order, dict):
        value = 'id order {:.0f}'.format(order.id_order)
        Exceptions.register_already_registered("Order", value)
    if isinstance(db_order, list):
        Exceptions.register_not_found(db_order[0], db_order[1])
    return db_order


@router.put("/{id_order}", response_model=Order)
def update_order(
    id_order: int,
    order: OrderCreate,
    db: Session = Depends(get_db),
    key=Depends(require_scope("order", write=True)),
):
    """
    Update an order (external — scope order=write, §4.3).

    Full-replacement PUT with the internal OrderCreate schema and
    update_order CRUD (same contract as PUT /order/{id_order} and
    its complete error handling): 404 with the CRM style when the
    row does not exist, 404 of foreign key (customer trip / seller)
    when validation fails.

    Contract quirk (internal contract preserved): the body carries
    the full OrderCreate, id_order included.
    """
    db_order = crud.update_order(db, id_order, order)
    if db_order is None:
        Exceptions.register_not_found("Order", id_order)
    elif isinstance(db_order, list):
        Exceptions.register_not_found(db_order[0], db_order[1])
    return db_order
