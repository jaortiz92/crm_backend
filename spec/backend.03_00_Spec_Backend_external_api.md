# Spec Backend: Capa de API Externa - API Keys + /external/v1 (BE-EXTERNAL-API)

**ID de funcionalidad:** BE-EXTERNAL-API
**Version:** 1.0 - **Fecha:** 2026-12-01
**Consumidor:** Otra aplicacion web first-party (servidor de la otra web; consumo server-to-server)
**Complejidad estimada:** MEDIA (Fase 1: nucleo 1-2 dias - Fase 2: TLS/CORS/OpenAPI 1-3 dias)
**Convenciones obligatorias:** AGENTS.md (nomenclatura camelCase de archivos, checklist de registro en 4 puntos, CRUD estilo db.query, sin Alembic)
**Estado:** Decisiones D1-D8 validadas con producto el 2026-12-01 (seccion 3)

---

## 1. Resumen

Habilitar que otra aplicacion web first-party (propia, de confianza) consuma y alimente la informacion del backend CRM, anadiendo una **capa de acceso externo** sobre la API actual **sin modificar el funcionamiento del CRM interno**. El acceso se controla con **API Keys por consumidor**, **scopes configurables por modulo** y **permisos de lectura/escritura por modulo**, protegidos por rate limiting, HTTPS (Fase 2) y un contrato OpenAPI entregado de forma controlada.

```
+---------------+   HTTPS + X-API-Key   +-------------+      +------------------------------+
|   Otra Web    | --------------------> | nginx (TLS) | ---> | FastAPI CRM (puerto interno) |
| (servidor de  |                       +-------------+      |                              |
|  la otra web) |                                            |  /external/v1/* -> API Key   |
+---------------+                                            |       + scope + rate limit    |
                                                             |  /api-keys/*    -> JWT admin |
 [Frontend Vue CRM] -- JWT login --> /users, /budget, ...     |  rutas internas -> JWT (SIN   |
      (sin cambios)                                          |       CAMBIOS)               |
                                                             +------------------------------+
```

## 2. Alcance

### 2.1 Dentro del alcance

- Nueva entidad `ApiKey` (modelo, schemas, CRUD, API) siguiendo el checklist de 4 puntos del proyecto.
- Dependencias de autenticacion externa: `require_api_key`, `require_scope`.
- Router externo versionado `/external/v1/` con modulos montados explicitamente (allow-list en codigo).
- Rate limiting por key, contrato de errores estandar, auditoria basica por logs.
- Endpoints de administracion de keys `/api-keys` (protegidos por JWT del CRM, `get_current_user`).
- Entrega controlada del contrato OpenAPI al equipo de la otra web.
- Endurecimiento de produccion: HTTPS y CORS (Fase 2).

### 2.2 Fuera del alcance

- Cambios en los routers internos del CRM ni en el frontend Vue (regresion: cero cambios funcionales).
- Migraciones Alembic (se mantiene `Base.metadata.create_all`).
- OAuth2 Authorization Server / API Gateway dedicado (se justifica API Key para consumo first-party server-to-server).
- UI de administracion de keys en el frontend Vue (fase opcional 3).
- Login de visitantes de la otra web con cuentas del CRM.

## 3. Decisiones validadas con el producto

| # | Decision | Resultado |
|---|---|---|
| D1 | Consumidor first-party confiable, consumo **server-to-server** | Aceptada |
| D2 | Credencial de **servicio** (no cuentas de usuario CRM) | Aceptada |
| D3 | **Scopes configurables por key** (en BD, sin tocar codigo) | Elegida (ajuste a suposicion de alcance fijo) |
| D4 | **Read/Write por modulo** - escritura concedida modulo a modulo, default solo lectura | Elegida (ajuste a suposicion de solo-lectura) |
| D5 | API Key en header `X-API-Key`, hash SHA-256 en BD, revocable y expirable | Aceptada |
| D6 | Prefijo versionado `/external/v1/` separado de rutas internas | Aceptada |
| D7 | Rate limiting por key, HTTPS obligatorio en produccion | Aceptada |
| D8 | Mismo despliegue nginx/FastAPI; convenciones actuales del proyecto | Aceptada |
| D9 | **Adaptadores explicitos por modulo** para incorporar nuevos modulos (orders, invoices...): ~60-80 lineas que reutilizan CRUD/schemas existentes; factory generico con registro evaluado y DIFERIDO hasta superar ~8-10 modulos en la superficie | Elegida (2026-12-01) |

## 4. Especificacion funcional

### 4.1 Ciclo de vida de una API Key

| Estado | Transicion | Efecto |
|---|---|---|
| **Activa** | Creacion por admin CRM (`POST /api-keys`) | Acceso segun scopes |
| Activa -> **Revocada** | `PATCH /api-keys/{id} {is_active: false}` o `DELETE` | Deniega inmediatamente, sin reiniciar servicio |
| Activa -> **Expirada** | `expires_at < ahora` (evaluado en cada request) | Deniega (403) |
| Cualquiera -> **Rotada** | Crear key nueva + revocar la anterior | Ventana de transicion controlada |

Reglas de la credencial:

- Formato: `crm_<43 caracteres aleatorios>` (`secrets.token_urlsafe(32)`).
- La key cruda se muestra UNA sola vez en la respuesta de creacion; en BD solo se guarda `key_hash` (SHA-256) y `key_prefix` (primeros 12 caracteres, para identificacion en logs).
- Nunca se acepta por query param, ni se loguea completa.

### 4.2 Modelo de scopes (configurable por key)

- Columna `scopes` (TEXT, CSV) con el patron de parseo CSV ya usado en `settings.py` (`COLLAB_VIEW_ROLES`).
- Formato: `<recurso>=<read|write>`. **`write` implica `read`.** Ejemplo: `customer=write,brand=read,order=read`.
- Regla de dos capas:
  1. **Capa codigo (allow-list):** un modulo solo es accesible externamente si su router esta montado bajo `/external/v1/`. Los modulos **nunca montables** sin revision de seguridad explicita: `user`, `role`, `token`, `budget` (incluye colaboradores/salarios), `query`, `photo`.
  2. **Capa datos (scopes):** aun montado, cada key solo accede a los modulos otorgados. **Un scope no puede otorgar lo que no esta montado.**

### 4.3 Superficie de endpoints

Gestion de keys (JWT del CRM, `get_current_user`):

| Metodo | Ruta | Descripcion |
|---|---|---|
| POST | `/api-keys` | Crear key -> devuelve `{..., "api_key": "<cruda>"}` (unica vez) |
| GET | `/api-keys` | Lista enmascarada (prefix, nombre, scopes, estado, limite) - nunca la key cruda |
| PATCH | `/api-keys/{id}` | Modificar scopes, `is_active`, `rate_limit_per_minute`, `expires_at` |
| DELETE | `/api-keys/{id}` | Revocacion definitiva |

Superficie externa (header `X-API-Key`) - patron replicable; Fase 1 incluye dos modulos de referencia:

| Metodo | Ruta | Scope requerido |
|---|---|---|
| GET | `/external/v1/customers?limit=&offset=` | `customer=read` |
| GET | `/external/v1/customers/{id}` | `customer=read` |
| POST | `/external/v1/customers` | `customer=write` |
| PUT | `/external/v1/customers/{id}` | `customer=write` |
| GET | `/external/v1/brands?limit=&offset=` | `brand=read` (ejemplo solo-lectura) |

Expansion (2026-12-01/02, estrategia D9): la superficie externa pasa de 2 a 13 modulos: `invoice`, `invoiceDetail`, `line`, `zone`, `collection`, `city`, `department`, `brand` y `reference` read-only (scope = nombre singular del modulo; lista paginada + detalle por id reflejando la forma del router interno; los details son listados globales como en el interno) y `contact`, `order` y `orderDetail` R/W habilitados a posteriori (GET/POST/PUT con scope `<modulo>=write`, misma forma que customer). Quirk de order (contrato interno exacto): `OrderCreate` exige `id_order` suministrado por el consumidor (409 si ya existe); el CRUD valida FKs `customer_trip`/`seller` (404 estilo CRM si faltan). Unicamente `customer`, `contact`, `order` y `orderDetail` conceden escritura en `/external/v1`.

Organizacion por categorias (2026-12-01, contenido vigente 2026-12-02): la superficie se documenta en 4 grupos mediante OpenAPI tags — SOLO documentacion, las rutas y los scopes NO cambian: `External · Comercial` (customer, contact), `External · Ventas` (order, orderDetail, invoice, invoiceDetail), `External · Catálogos` (brand, line, collection, reference) y `External · Geografía` (city, department, zone). Los tags se asignan en los includes de `app/api/external/__init__.py` y sus descripciones se declaran en `app/main.py` (`_EXTERNAL_OPENAPI_TAGS`); el contrato exportado incluye la seccion `tags`.

Regla de negocio (NFR-S3): todo listado externo **debe paginar** (`limit` maximo 100, `offset`), evitando dumps masivos de la base de datos. Los handlers externos **reutilizan el CRUD existente** (`db.query(...).filter(...)`), no duplican logica de negocio.

### 4.4 Contrato de errores estandar

| Codigo | Motivo | Cuerpo (detail) |
|---|---|---|
| 401 | Key ausente o invalida | "API key invalida o ausente" |
| 403 | Key valida pero **inactiva/expirada** o **scope insuficiente** | "API key inactiva o expirada" / "Scope insuficiente para este recurso" |
| 404 | Recurso no existe | estilo actual del CRM |
| 429 | Rate limit excedido | incluye header `Retry-After` en segundos |
| 503 | Kill-switch `EXTERNAL_API_ENABLED=false` | "API externa deshabilitada" |
| 422 | Validacion Pydantic | default FastAPI, reutiliza schemas existentes |

### 4.5 Rate limiting

- Ventana deslizante en memoria, contada **por `api_key.id`**, limite por key (`rate_limit_per_minute`, default 60, configurable).
- Al exceder: `429` + `Retry-After`. Operacion O(1) con `deque` + lock; no bloquea el event loop.
- Limitacion documentada: valido para 1-2 workers uvicorn; si se escala horizontalmente, migrar a Redis (Fase 3).

### 4.6 Auditoria

- Cada request externa registra: `timestamp`, `key_prefix`, metodo, ruta, codigo de respuesta (logs estructurados de la app, capturados por Docker).
- Tabla de auditoria en BD y estadisticas de uso: Fase 3 (opcional).

## 5. Especificacion tecnica

### 5.1 Modelo de datos - `app/models/apiKey.py` (camelCase)

```python
class ApiKey(Base):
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
```

Tabla creada automaticamente por `Base.metadata.create_all` al iniciar (sin Alembic, segun convencion).

### 5.2 Dependencias de autenticacion - `app/core/externalAuth.py` (archivo nuevo)

```python
def hash_key(raw: str) -> str:
    return hashlib.sha256(raw.encode()).hexdigest()

def generate_api_key() -> tuple[str, str, str]:          # (raw, prefix, hash)
    raw = f"crm_{secrets.token_urlsafe(32)}"
    return raw, raw[:12], hash_key(raw)

def parse_scopes(csv: str) -> dict[str, str]:            # "customer=write,brand=read"
    # mismo patron del validator COLLAB_VIEW_ROLES de settings.py

def require_api_key(x_api_key: str = Header(..., alias="X-API-Key"),
                    db: Session = Depends(get_db)) -> ApiKey:
    # 0) 503 si settings.EXTERNAL_API_ENABLED es False
    # 1) Lookup por hash  2) 401 si no existe
    # 3) 403 si !is_active o expires_at vencida
    # 4) check_rate_limit(key) -> 429 con Retry-After si excede
    # 5) log de auditoria (prefix, method, path) y retornar la fila

def require_scope(module: str, write: bool = False):
    def dep(key: ApiKey = Depends(require_api_key)) -> ApiKey:
        # 403 si module no otorgado, o si write=True y el otorgado no es "write"
    return dep
```

No se reutiliza `get_current_user` para el acceso externo: son rutas de autenticacion independientes.

### 5.3 Estructura de archivos y registro (checklist de 4 puntos del proyecto)

| Archivo nuevo | Registro requerido |
|---|---|
| `app/models/apiKey.py` | `app/models/__init__.py` |
| `app/schemas/apiKey.py` (`ApiKeyCreate`, `ApiKeyUpdate`, `ApiKeyOut`, `ApiKeyCreated`) | `app/schemas/__init__.py` (import explicito) |
| `app/crud/apiKey.py` (estilo legacy `db.query().filter()`) | `app/crud/__init__.py` (`from .apiKey import *`) |
| `app/api/apiKey.py` (gestion admin) | `app/api/__init__.py` **y** `app.include_router(...)` en `app/main.py` |
| `app/core/externalAuth.py` | - (nucleo, sin registro) |
| `app/api/external/__init__.py` -> `external = APIRouter(prefix="/external/v1", tags=["external"])` + sub-routers `customer.py`, `brand.py` | `app/api/__init__.py` y `app/main.py` (`include_router(external)`) |

### 5.4 Cambios en archivos existentes

| Archivo | Cambio |
|---|---|
| `app/main.py` | `include_router(api_key)` + `include_router(external)`. Los ~34 routers internos quedan intactos. |
| `app/settings.py` | Anadir `EXTERNAL_API_RATE_LIMIT_DEFAULT: int = 60` y `EXTERNAL_API_ENABLED: bool = True` (kill-switch). |
| `.env.production` | Agregar dominio de la otra web a `BACKEND_CORS_ORIGINS` (solo si hay llamadas desde navegador). |
| nginx (prod) | Terminacion TLS con dominio propio (p. ej. api.tudominio.com), redireccion HTTP->HTTPS. Hoy :80 sin TLS - **bloqueante para Fase 2**. |
| `main.py` CORS (recomendado) | En produccion, reemplazar `allow_methods=["*"], allow_headers=["*"]` por listas explicitas. |
| requirements | Ninguna dependencia nueva (rate limiter en memoria con stdlib). |

### 5.5 Contrato OpenAPI

- Produccion: docs internas siguen deshabilitadas (como hoy). El contrato externo se **exporta y entrega fuera de banda**: el artefacto versionado es `spec/openapi-external-v1.json` (solo paths `/external/v1/*`, los schemas referenciados y los tags de agrupacion por categorias, con autoverificacion AC-10).
- Regenerar tras cambios en la superficie externa: `docker exec crm_backend_dev python scripts/exportExternalOpenapi.py` (equivalente en host: desde `crm_backend/`, `venv_backend\Scripts\python.exe scripts\exportExternalOpenapi.py` con las env vars de `.env.development`).
- El documento se versiona junto a esta especificacion; cambios breaking = nuevo prefijo `/external/v2/`.

## 6. Cuidados de seguridad (checklist de implementacion)

1. Nunca almacenar/loguear la key cruda - solo SHA-256 + prefix visible.
2. Allow-list de modulos en codigo: jamas montar `user`, `role`, `token`, `budget` (salarios, Ley 1581), `query`, `photo` en el router externo; los scopes no pueden otorgar lo no montado.
3. Paginacion obligatoria en todos los GET externos (limite max. 100).
4. Rate limiting por key antes de tocar la base de datos de negocio.
5. HTTPS/TLS obligatorio en produccion; key viaja solo en header (no query param).
6. Revocacion y expiracion efectivas en la siguiente request.
7. Validacion estricta con Pydantic: los POST/PUT externos reutilizan los schemas `Create/Update` existentes.
8. CORS con origenes explicitos; nunca `*` combinado con `allow_credentials=True`.
9. Rotacion de keys documentada (crear nueva -> migrar consumidor -> revocar vieja).
10. Cumplimiento Ley 1581/2012: los datos personales de clientes que crucen a la otra web requieren base legitima de tratamiento; salarios/colaboradores y credenciales de usuarios quedan excluidos por diseno.

## 7. Requisitos no funcionales

| ID | Requisito | Meta |
|---|---|---|
| NFR-P1 | Overhead de autenticacion externa (hash + lookup + limite) | <= 10 ms p95 por request |
| NFR-A1 | Disponibilidad de la superficie externa | La del propio backend; sin componente nuevo |
| NFR-S1 | Cifrado en transito | TLS 1.2+ obligatorio en produccion |
| NFR-S2 | Confidencialidad de credenciales | SHA-256 en BD; key cruda irrecuperable |
| NFR-S3 | Proteccion de datos | Paginacion forzada; exclusion de modulos sensibles |
| NFR-C1 | Cumplimiento | Ley 1581/2012 (datos personales y salarios) |
| NFR-E1 | Escalabilidad del rate limiter | Valid o 1-2 workers; Redis en Fase 3 si se escala |

## 8. Criterios de aceptacion

| ID | Criterio (verificable) |
|---|---|
| AC-01 | Request a `/external/v1/customers` sin `X-API-Key` -> 401 con contrato de errores. |
| AC-02 | Key activa con `customer=read` -> GET devuelve lista paginada (<=100 por pagina). |
| AC-03 | Key con `brand=read` pero sin `customer` -> GET customers -> 403 scope insuficiente. |
| AC-04 | Key con `customer=read` -> POST `/external/v1/customers` -> 403. |
| AC-05 | Key con `customer=write` -> POST crea cliente y devuelve el recurso (mismo comportamiento que el endpoint interno). |
| AC-06 | `PATCH /api-keys/{id} {is_active:false}` -> la request externa siguiente con esa key -> 403 sin reiniciar el backend. |
| AC-07 | Key con `expires_at` vencida -> 403. |
| AC-08 | Exceder `rate_limit_per_minute` con la misma key -> 429 con `Retry-After`. |
| AC-09 | `GET /api-keys` nunca expone la key cruda; la respuesta de creacion la muestra una unica vez. |
| AC-10 | El contrato OpenAPI exportado (solo `/external/v1/*`) no contiene paths de `user`, `role`, `token`, `budget`, `collaborator` ni `/api-keys`. |
| AC-11 | Regresion cero: los tests del frontend pasan y el CRUD del CRM interno funciona sin cambios con JWT. |
| AC-12 | Tests pytest de `externalAuth` cubren: key valida, invalida, revocada, expirada, scope insuficiente y limite excedido. |
| AC-13 | Key con `contact=write` -> POST/PUT `/external/v1/contacts` crea/actualiza contacto (AC-05 por modulo); con `contact=read` -> 403. |
| AC-14 | Key con `order=write` -> POST/PUT `/external/v1/orders` crea/actualiza con el contrato interno exacto (id_order provisto por el consumidor; 409 si ya existe; 404 de FK por `validate_foreign_keys`); con `order=read` -> 403. |
| AC-15 | Key con `orderDetail=write` -> POST/PUT `/external/v1/orderDetails` crea/actualiza (CRUD sin validacion extra, igual que el interno); con `orderDetail=read` -> 403. |

## 9. Plan de implementacion por fases

| Fase | Contenido | Bloqueantes |
|---|---|---|
| **F1 - Nucleo** | Entidad `ApiKey` (4 puntos), `externalAuth.py`, router `/external/v1` con `customer`, `contact`, `order` y `orderDetail` (R/W; ordenes ampliada 2026-12-02) y 9 modulos read-only (expansion 2026-12-01/02, ver 4.3), `/api-keys` admin, rate limiting, tests | Ninguno - funciona en dev Docker actual |
| **F2 - Exposicion segura** | TLS en nginx con dominio real, CORS del dominio de la otra web, exportacion y entrega del OpenAPI | Requiere dominio + certificado |
| **F3 - Operacion (opcional)** | Tabla de auditoria en BD, Redis para rate limit multi-worker, UI admin de keys en Vue | Solo si hay multiples workers o varios consumidores |

## 10. Trazabilidad: decision -> requisito

| Decision validada | Requisitos que la implementan |
|---|---|
| D1-D2 consumidor first-party, server-to-server, credencial de servicio | 4.1, 4.3, 5.2 |
| D3 scopes configurables por key | 4.2, 5.1 (scopes CSV) |
| D4 read/write por modulo | 4.2, 4.4, `require_scope(write=True)` |
| D6 prefijo versionado separado | 4.3, 5.3 |
| D5 API Key por consumidor | 4.1, 5.1, 5.2 |
| D7 rate limiting | 4.5 |
| D7 HTTPS y CORS | 5.4, NFR-S1 |
| D8 despliegue y convenciones actuales | 5.1, 5.3 |

## 11. Preguntas abiertas (no bloquean Fase 1)

1. Cual sera el dominio real de la otra web y de la API en produccion? (necesario para CORS y TLS de Fase 2).
2. Que rol del CRM administrara las keys? (default implementado: cualquier usuario autenticado via `get_current_user`; pendiente restringir a rol admin).
3. La otra web hara alguna llamada desde el navegador? Si no, el cambio de CORS es solo documentacion.
