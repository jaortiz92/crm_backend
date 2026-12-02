"""
External API Authentication Core (BE-EXTERNAL-API, spec backend.03_00 §5.2)

Dependencias de acceso para el router /external/v1. Es una via de
autenticacion INDEPENDIENTE del JWT del CRM: no se reutiliza
get_current_user (§5.2), la credencial es de servicio (D2) y llega
en el header X-API-Key.

Ciclo de una request externa (§4.4/§5.2):
    0) 503 si el kill-switch EXTERNAL_API_ENABLED=False
    1) 401 "API key invalida o ausente" sin header o con key que no
       resuelve a ninguna fila (lookup SOLO por hash SHA-256)
    2) 403 "API key inactiva o expirada" si is_active=False o
       expires_at < ahora (evaluado en CADA request, revocacion
       efectiva sin reiniciar, AC-06/AC-07)
    3) 429 "Rate limit excedido" + header Retry-After si la key
       supero su ventana deslizante (§4.5)
    4) log de auditoria (timestamp + key_prefix + metodo + ruta;
       NUNCA la key cruda ni el hash completo, §6.1) y retorno de
       la fila para require_scope.

require_scope(module, write=False) aplica la capa datos del modelo
de scopes (§4.2): el modulo debe estar otorgado y, si write=True,
el otorgado debe ser exactamente "write" (write implica read).
La capa codigo (allow-list) la resuelve el montaje del router
external: JAMAS se montan user, role, token, budget, query, photo.
"""

# Python
import hashlib
import logging
import math
import secrets
import threading
import time
from collections import defaultdict, deque
from datetime import datetime
from typing import Optional

# FastAPI
from fastapi import Depends, Header, HTTPException, Request, status

# SQLAlchemy
from sqlalchemy.orm import Session

# App
from app import get_db
from app.models.apiKey import ApiKey as ApiKeyModel
from app.settings import settings


logger = logging.getLogger(__name__)

# Ventana deslizante del rate limiter (§4.5): memoria del proceso,
# contada por api_key.id. Valida para 1-2 workers uvicorn (NFR-E1);
# Redis solo en Fase 3 si se escala horizontalmente.
RATE_LIMIT_WINDOW_SECONDS = 60
_rate_limit_windows = defaultdict(deque)   # api_key.id -> deque[timestamps]
_rate_limit_lock = threading.Lock()


def hash_key(raw: str) -> str:
    """SHA-256 hex de la key cruda (§5.2). Es lo UNICO que se persiste."""
    return hashlib.sha256(raw.encode()).hexdigest()


def generate_api_key() -> tuple[str, str, str]:
    """
    (raw, prefix, hash) — formato `crm_<43 chars>` via
    secrets.token_urlsafe(32) (§4.1). El prefijo (primeros 12 chars)
    es el identificador visible para logs; el hash es lo que se
    guarda en BD.
    """
    raw = f"crm_{secrets.token_urlsafe(32)}"
    return raw, raw[:12], hash_key(raw)


def parse_scopes(csv: str) -> dict[str, str]:
    """
    "customer=write,brand=read" -> {"customer": "write", "brand": "read"}

    Parseo TOLERANTE con el mismo patron del validator
    COLLAB_VIEW_ROLES de settings.py (split CSV + strip + descarte
    de vacios): un token malformado se ignora, nunca lanza 500.
    Solo niveles validos "read"/"write" (write implica read, §4.2).
    """
    if not csv:
        return {}
    parts = [p.strip() for p in csv.split(",")]
    scopes = {}
    for part in parts:
        if not part or "=" not in part:
            continue
        module, _, level = part.partition("=")
        module = module.strip()
        level = level.strip().lower()
        if module and level in ("read", "write"):
            scopes[module] = level
    return scopes


def check_rate_limit(
    key_id: int, limit: int, now: Optional[float] = None
) -> Optional[int]:
    """
    Ventana deslizante O(1) (deque + lock, §4.5). Cuenta la request y
    devuelve None si cabe en el limite; si lo excede NO la cuenta y
    devuelve los segundos de Retry-After (minimo 1).

    Pure-stdlib y sin BD: los tests unitarios inyectan `now` y usan
    reset_rate_limits().
    """
    if not limit or limit <= 0:
        limit = settings.EXTERNAL_API_RATE_LIMIT_DEFAULT
    now = time.monotonic() if now is None else now
    with _rate_limit_lock:
        window = _rate_limit_windows[key_id]
        while window and window[0] <= now - RATE_LIMIT_WINDOW_SECONDS:
            window.popleft()
        if len(window) >= limit:
            elapsed = now - window[0]
            return max(1, math.ceil(RATE_LIMIT_WINDOW_SECONDS - elapsed))
        window.append(now)
        return None


def reset_rate_limits() -> None:
    """Higiene entre pruebas: vacia todas las ventanas deslizantes."""
    with _rate_limit_lock:
        _rate_limit_windows.clear()


def _audit(key_prefix: str, request: Request, event: str) -> None:
    """
    Log de auditoria (§4.6): key_prefix + metodo + ruta. La key cruda
    y el hash completo JAMAS se loguean (§6.1); con un prefijo
    desconocido (401) se deja constancia igualmente.
    """
    logger.info(
        "external_api %s key_prefix=%s %s %s",
        event, key_prefix, request.method, request.url.path,
    )


def require_api_key(
    request: Request,
    x_api_key: Optional[str] = Header(None, alias="X-API-Key"),
    db: Session = Depends(get_db),
) -> ApiKeyModel:
    """
    Dependencia de autenticacion externa (§5.2).

    El header es Optional a proposito: la spec exige que la key
    ausente responda 401 con el contrato de errores (AC-01), y el
    Header(...) obligatorio de FastAPI devolveria 422.
    """
    # 0) Kill-switch (§4.4): capa externa deshabilitada sin tocar
    # las rutas internas del CRM.
    if not settings.EXTERNAL_API_ENABLED:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="API externa deshabilitada",
        )

    # 1) Key ausente -> 401 (no 422: contrato de errores §4.4)
    if not x_api_key:
        _audit("(sin-header)", request, "denegada")
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="API key invalida o ausente",
        )

    # 2) Lookup SOLO por hash (la key cruda jamas toca la BD, §6.1)
    db_api_key = db.query(ApiKeyModel).filter(
        ApiKeyModel.key_hash == hash_key(x_api_key)
    ).first()
    if db_api_key is None:
        _audit("(desconocida)", request, "denegada")
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="API key invalida o ausente",
        )

    # 3) Inactiva o expirada -> 403 (revocacion/expiracion efectiva
    # en la siguiente request, AC-06/AC-07). expires_at es naive UTC.
    expired = (
        db_api_key.expires_at is not None
        and db_api_key.expires_at < datetime.utcnow()
    )
    if not db_api_key.is_active or expired:
        _audit(db_api_key.key_prefix, request, "denegada")
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="API key inactiva o expirada",
        )

    # 4) Rate limit por key ANTES de tocar datos de negocio (§6.4);
    # contado por api_key.id con el limite propio de la key.
    retry_after = check_rate_limit(
        db_api_key.id,
        db_api_key.rate_limit_per_minute
        or settings.EXTERNAL_API_RATE_LIMIT_DEFAULT,
    )
    if retry_after is not None:
        _audit(db_api_key.key_prefix, request, "rate-limited")
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Rate limit excedido",
            headers={"Retry-After": str(retry_after)},
        )

    # 5) Auditoria de acceso concedido (§4.6)
    _audit(db_api_key.key_prefix, request, "autorizada")
    return db_api_key


def require_scope(module: str, write: bool = False):
    """
    Factory de dependencia para la capa datos del modelo de scopes
    (§4.2): 403 "Scope insuficiente para este recurso" si el modulo
    no esta otorgado o si write=True y el otorgado no es "write".
    Un scope no puede otorgar lo que no esta montado (capa codigo:
    allow-list del router external).
    """
    def dep(key: ApiKeyModel = Depends(require_api_key)) -> ApiKeyModel:
        granted = parse_scopes(key.scopes).get(module)
        if granted is None or (write and granted != "write"):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Scope insuficiente para este recurso",
            )
        return key
    return dep
