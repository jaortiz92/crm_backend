"""
External Orders API (BE-EXTERNAL-API, spec backend.03_00 §4.3)

Modulo order bajo /external/v1/orders: SOLO-LECTURA (adaptador
explicito D9). Reutiliza el CRUD existente del CRM interno
(get_orders / get_order_by_id y el schema Order) sin duplicar
logica; paginacion obligatoria limit<=100 (NFR-S3).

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
from app.schemas import Order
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
