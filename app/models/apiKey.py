# Python
from datetime import datetime
# SQLalchemy
from sqlalchemy import (
    Column,
    Integer, String, Boolean, DateTime
)

# APP
from app.db import Base


class ApiKey(Base):
    """
    Credencial de servicio para la API externa /external/v1
    (BE-EXTERNAL-API, spec backend.03_00 §5.1).

    La key cruda NUNCA se persiste: solo su SHA-256 (key_hash) y un
    prefijo visible (key_prefix, primeros 12 caracteres) para
    identificacion en logs de auditoria (§4.1/§6.1).
    """
    __tablename__ = "api_key"

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String(100), unique=True, nullable=False)      # "Web Corporativa"
    key_prefix = Column(String(16), nullable=False)              # visible p/ logs: "crm_9f2A"
    key_hash = Column(String(64), unique=True, nullable=False)   # SHA-256 hex
    scopes = Column(String, nullable=False, default="")           # CSV: "customer=write,brand=read"
    rate_limit_per_minute = Column(Integer, nullable=False, default=60)
    is_active = Column(Boolean, nullable=False, default=True)
    expires_at = Column(DateTime, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
