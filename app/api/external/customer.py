"""
External Customers API (BE-EXTERNAL-API, spec backend.03_00 §4.3)

Modulo customer bajo /external/v1/customers, patron replicable de la
superficie externa (§9 Fase 1): read con require_scope("customer"),
write (POST/PUT) con require_scope("customer", write=True).

REUTILIZA el CRUD y los schemas Create existentes del CRM interno
(§4.3/§6.7): get_customer_by_id / get_customers / create_customer /
update_customer y CustomerCreate/Customer — sin duplicar logica de
negocio ni validar dos veces (la validacion estricta ya la hace
Pydantic con el MISMO schema del endpoint interno).

El listado NO depende de un usuario del CRM: la credencial es de
servicio (D2), por lo que se reusa la rama sin filtro de
get_customers pasando el access_type de acceso total ("all" —
Constants.ROLES[FULL_ACCESS], mismo listado que ve hoy cualquier rol
full-access) y paginando con limit<=100 (NFR-S3).
"""

# Python
from typing import List

# FastAPI
from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

# App
from app.schemas import Customer, CustomerCreate
from app import get_db
from app.core.externalAuth import require_scope
import app.crud as crud
from app.api.utils import Exceptions

router = APIRouter()

# access_type cuyo Constants.get_auth_to_customers responde ALL:
# listado completo sin filtro por vendedor (credencial de servicio).
_FULL_ACCESS_TYPE = "all"


@router.get("", response_model=List[Customer])
def get_customers(
    limit: int = Query(20, ge=1, le=100),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
    key=Depends(require_scope("customer")),
):
    """
    List customers (external, spec §4.3 — scope customer=read)

    Paginated: limit 1..100 (NFR-S3 forbids mass dumps), offset.
    401/403/429 per the external error contract (§4.4).
    """
    return crud.get_customers(
        db, None, _FULL_ACCESS_TYPE, skip=offset, limit=limit
    )


@router.get("/{id_customer}", response_model=Customer)
def get_customer_by_id(
    id_customer: int,
    db: Session = Depends(get_db),
    key=Depends(require_scope("customer")),
):
    """
    Show a customer (external — scope customer=read). 404 with the
    CRM style when the row does not exist.
    """
    db_customer = crud.get_customer_by_id(db, id_customer)
    if db_customer is None:
        Exceptions.register_not_found("Customer", id_customer)
    return db_customer


@router.post("", response_model=Customer)
def create_customer(
    customer: CustomerCreate,
    db: Session = Depends(get_db),
    key=Depends(require_scope("customer", write=True)),
):
    """
    Create a customer (external — scope customer=write, §4.3).

    Reuses the internal create (same CustomerCreate validation and
    same duplicate-document 409, §6.7); AC-05: behaves exactly like
    the internal POST /customer/.
    """
    db_customer = crud.create_customer(db, customer)
    if isinstance(db_customer, dict):
        if db_customer["value_already_registered"]:
            Exceptions.register_already_registered(
                "Customer", '{}'.format(customer.document)
            )
    return db_customer


@router.put("/{id_customer}", response_model=Customer)
def update_customer(
    id_customer: int,
    customer: CustomerCreate,
    db: Session = Depends(get_db),
    key=Depends(require_scope("customer", write=True)),
):
    """
    Update a customer (external — scope customer=write, §4.3).

    Full-replacement PUT with the internal CustomerCreate schema and
    update_customer CRUD (same contract as PUT /customer/{id}).
    404 when the row does not exist.
    """
    db_customer = crud.update_customer(db, id_customer, customer)
    if db_customer is None:
        Exceptions.register_not_found("Customer", id_customer)
    return db_customer
