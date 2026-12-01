"""
External Contacts API (BE-EXTERNAL-API, spec backend.03_00 §4.3)

Modulo contact bajo /external/v1/contacts (adaptador explicito D9):
GET lista/detalle (read) + POST/PUT (write — edicion habilitada
2026-12-01). El CRUD interno de listado es simple (sin
id_user/access_type), asi que se usa directo. Reutiliza
get_contacts / get_contact_by_id / create_contact / update_contact
y los schemas Contact/ContactCreate sin duplicar logica; paginacion
obligatoria limit<=100 (NFR-S3). AC-13: mismo comportamiento que el
POST/PUT interno (validacion con el MISMO ContactCreate, §6.7).

Los datos personales que crucen a la otra web quedan cubiertos por
la base legitima de tratamiento del consumidor first-party (§6.10);
salarios/colaboradores y credenciales siguen excluidos por diseno
(los modulos budget/user no estan montados, §4.2).
"""

# Python
from typing import List

# FastAPI
from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

# App
from app.schemas import Contact, ContactCreate
from app import get_db
from app.core.externalAuth import require_scope
import app.crud as crud
from app.api.utils import Exceptions

router = APIRouter()


@router.get("", response_model=List[Contact])
def get_contacts(
    limit: int = Query(20, ge=1, le=100),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
    key=Depends(require_scope("contact")),
):
    """
    List contacts (external, spec §4.3 — scope contact=read)

    Paginated: limit 1..100 (NFR-S3 forbids mass dumps), offset.
    401/403/429 per the external error contract (§4.4).
    """
    return crud.get_contacts(db, skip=offset, limit=limit)


@router.get("/{id_contact}", response_model=Contact)
def get_contact_by_id(
    id_contact: int,
    db: Session = Depends(get_db),
    key=Depends(require_scope("contact")),
):
    """
    Show a contact (external — scope contact=read). 404 with the
    CRM style when the row does not exist.
    """
    db_contact = crud.get_contact_by_id(db, id_contact)
    if db_contact is None:
        Exceptions.register_not_found("Contact", id_contact)
    return db_contact


@router.post("", response_model=Contact)
def create_contact(
    contact: ContactCreate,
    db: Session = Depends(get_db),
    key=Depends(require_scope("contact", write=True)),
):
    """
    Create a contact (external — scope contact=write, spec §4.3).

    Reuses the internal create (same ContactCreate validation,
    §6.7); behaves exactly like the internal POST /contact/.
    """
    return crud.create_contact(db, contact)


@router.put("/{id_contact}", response_model=Contact)
def update_contact(
    id_contact: int,
    contact: ContactCreate,
    db: Session = Depends(get_db),
    key=Depends(require_scope("contact", write=True)),
):
    """
    Update a contact (external — scope contact=write, §4.3).

    Full-replacement PUT with the internal ContactCreate schema and
    update_contact CRUD (same contract as PUT /contact/{id_contact}).
    404 with the CRM style when the row does not exist.
    """
    db_contact = crud.update_contact(db, id_contact, contact)
    if db_contact is None:
        Exceptions.register_not_found("Contact", id_contact)
    return db_contact