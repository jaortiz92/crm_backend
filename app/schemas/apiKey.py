# Python
from datetime import datetime
from typing import Optional

# Pydantic
from pydantic import BaseModel, ConfigDict, Field


class ApiKeyCreate(BaseModel):
    """
    Alta de una credencial de servicio (spec backend.03_00 §4.3).

    La key cruda NO viaja aqui: el backend la genera (externalAuth)
    y la devuelve UNA sola vez en la respuesta de creacion.
    """
    name: str = Field(
        ...,
        min_length=1,
        max_length=100,
        description='Consumer name (max 100 characters), e.g. "Web Corporativa"'
    )
    scopes: str = Field(
        "",
        max_length=1000,
        description='CSV "<module>=<read|write>"; write implies read. '
                    'E.g. "customer=write,brand=read"'
    )
    rate_limit_per_minute: Optional[int] = Field(
        None,
        gt=0,
        description='Requests per minute allowed for this key '
                    '(default: EXTERNAL_API_RATE_LIMIT_DEFAULT)'
    )
    expires_at: Optional[datetime] = Field(
        None,
        description='Optional expiration (UTC); a past date denies immediately'
    )


class ApiKeyUpdate(BaseModel):
    """
    PATCH /api-keys/{id} (spec §4.3): todos los campos opcionales,
    solo los presentes se actualizan (exclude_unset).
    El nombre y el material de la key (hash/prefix) no son editables:
    la rotacion se hace creando una key nueva (§4.1).
    """
    scopes: Optional[str] = Field(
        None,
        max_length=1000,
        description='CSV "<module>=<read|write>"; write implies read'
    )
    is_active: Optional[bool] = Field(
        None,
        description='False revokes the key immediately (next request gets 403)'
    )
    rate_limit_per_minute: Optional[int] = Field(
        None,
        gt=0,
        description='Requests per minute allowed for this key'
    )
    expires_at: Optional[datetime] = Field(
        None,
        description='Optional expiration (UTC); null removes the expiration'
    )


class ApiKeyOut(BaseModel):
    """
    Lista/gestion enmascarada (AC-09): NUNCA expone key_hash ni la
    key cruda — solo el prefijo corto para identificar la key en logs.
    """
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    key_prefix: str
    scopes: str
    rate_limit_per_minute: int
    is_active: bool
    expires_at: Optional[datetime] = None
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None


class ApiKeyCreated(ApiKeyOut):
    """
    Respuesta de POST /api-keys: la key cruda se muestra UNA sola
    vez (§4.1); no hay recuperacion posterior (solo rotacion).
    """
    api_key: str = Field(
        ...,
        description='Raw API key — shown ONCE at creation; store it now'
    )
