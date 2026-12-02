# Python
from sqlalchemy.orm import Session

# App
from app.models.apiKey import ApiKey as ApiKeyModel
from app.schemas.apiKey import ApiKeyCreate, ApiKeyUpdate


def get_api_keys(db: Session, skip: int = 0, limit: int = 10) -> list[ApiKeyModel]:
    result = db.query(ApiKeyModel).offset(skip).limit(limit).all()
    return result


def get_api_key(db: Session, id_api_key: int) -> ApiKeyModel:
    result = db.query(ApiKeyModel).filter(
        ApiKeyModel.id == id_api_key).first()
    return result


def get_api_key_by_name(db: Session, name: str) -> ApiKeyModel:
    result = db.query(ApiKeyModel).filter(
        ApiKeyModel.name == name).first()
    return result


def get_api_key_by_hash(db: Session, key_hash: str) -> ApiKeyModel:
    """
    Lookup de autenticacion externa (§5.2): la key cruda llega solo
    como SHA-256 hex; jamas se consulta por la key en claro.
    """
    result = db.query(ApiKeyModel).filter(
        ApiKeyModel.key_hash == key_hash).first()
    return result


def create_api_key(
    db: Session, api_key: ApiKeyCreate, key_prefix: str, key_hash: str
) -> ApiKeyModel:
    """
    El material de la key (prefix + hash) lo genera la capa API con
    externalAuth.generate_api_key() y se recibe YA derivado: la key
    cruda nunca entra al CRUD ni a la BD (§6.1).
    """
    db_api_key = ApiKeyModel(
        name=api_key.name,
        key_prefix=key_prefix,
        key_hash=key_hash,
        scopes=api_key.scopes or "",
        rate_limit_per_minute=(
            api_key.rate_limit_per_minute
            if api_key.rate_limit_per_minute is not None else 60
        ),
        expires_at=api_key.expires_at,
    )
    db.add(db_api_key)
    db.commit()
    db.refresh(db_api_key)
    return db_api_key


def update_api_key(db: Session, id_api_key: int, api_key: ApiKeyUpdate) -> ApiKeyModel:
    db_api_key = db.query(ApiKeyModel).filter(
        ApiKeyModel.id == id_api_key).first()
    if db_api_key:
        for key, value in api_key.model_dump(exclude_unset=True).items():
            setattr(db_api_key, key, value)
        db.commit()
        db.refresh(db_api_key)
    return db_api_key


def delete_api_key(db: Session, id_api_key: int) -> bool:
    db_api_key = db.query(ApiKeyModel).filter(
        ApiKeyModel.id == id_api_key).first()
    if db_api_key:
        db.delete(db_api_key)
        db.commit()
        return True
    return False
