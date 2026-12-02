"""
External API Smoke Tests (spec backend.03_00, BE-EXTERNAL-API, Fase 1)

Prueba la capa de acceso externo X-API-Key + scopes + rate limit y la
gestion admin de keys /api-keys (JWT del CRM):

- AC-01: GET /external/v1/customers sin X-API-Key => 401; key invalida => 401
- AC-02: key customer=write => GET lista paginada 200 (<=100 por pagina)
- AC-03: key brand=read (sin customer) => GET customers => 403 scope
- AC-04: key customer=read => POST customers => 403 (write sin permiso)
- AC-05: key customer=write => POST/PUT crea/actualiza y devuelve el recurso
- AC-06: PATCH /api-keys/{id} {is_active:false} => request siguiente => 403
- AC-07: key expirada => 403
- AC-08: exceder rate_limit_per_minute => 429 con Retry-After
- AC-09: POST /api-keys muestra la key cruda UNA vez; GET /api-keys jamas
         la expone (ni la key cruda ni el hash)
- AC-10/AC-11 (parcial): openapi solo monta la allow-list bajo
         /external/v1 (customer/contact/order/orderDetail R/W +
         9 modulos read-only, spec 4.3) y el JWT interno sigue
         funcionando
- Expansion read-only (spec 4.3, adaptadores D9): 200 con scope +
         403 sin scope para order/invoice (listado con access_type
         de servicio), invoiceDetail (listado global) y
         city/references (catalogo simple)
- Contact write (spec 4.3): POST/PUT contacts con contact=write
          (main); 403 con key sin write; FKs reales (cliente dedicado
          externo + role/city existentes) y cleanup interno
- Order/orderDetail write (spec 4.3): POST/PUT orders y
          orderDetails con order=write/orderDetail=write (main);
          403 con key sin write; FKs reales (primer order de la
          BD + primer brand) y cleanup interno (DELETE
          /order_detail/{id} y DELETE /order/{id_order} con
          with_details=true)
- Unit tests (sin BD): hash_key, generate_api_key, parse_scopes,
         check_rate_limit y require_scope con objetos fake

Endpoints bajo prueba:
    POST/GET/PATCH/DELETE /api-keys*          - gestion admin (JWT)
    GET/POST/PUT /external/v1/customers*      - superficie externa
    GET /external/v1/brands*                  - superficie externa
    GET /external/v1/orders|invoices|invoiceDetails|cities|references*
                                             - expansion read-only
    GET/POST/PUT /external/v1/contacts*      - contact R/W (edicion)
    GET/POST/PUT /external/v1/orders|orderDetails*
                                             - ventas R/W (write)

Uso:
    1. Backend dev arriba: docker compose -f docker-compose-dev.yaml up
    2. .env_test con USERNAME y PASSWORD (ver .env_test.example)
    3. python test_external_api_smoke.py

Exit codes: 0 = todo OK (puede haber SKIPs), 1 = fallos,
            2 = backend no accesible (solo corren los unit tests)
"""

import sys
import time
import requests
from pathlib import Path
from dotenv import dotenv_values

# ══════════════════════════════════════════════════════════════
# CARGAR CONFIGURACION DESDE .env_test
# ══════════════════════════════════════════════════════════════

TEST_DIR = Path(__file__).parent
ENV_FILE = TEST_DIR / ".env_test"

if not ENV_FILE.exists():
    print(f"ERROR: No se encontro {ENV_FILE}")
    print("Crea .env_test con USERNAME y PASSWORD (ver .env_test.example)")
    sys.exit(1)

config = dotenv_values(ENV_FILE)

BASE_URL = config.get("BASE_URL", "http://127.0.0.1:8003").strip('"\'')
USERNAME = config.get("USERNAME", "").strip('"\'')
PASSWORD = config.get("PASSWORD", "").strip('"\'')

if not USERNAME or not PASSWORD:
    print("ERROR: USERNAME y PASSWORD son requeridos en .env_test")
    sys.exit(1)

EXTERNAL_CUSTOMERS = "/external/v1/customers"
EXTERNAL_BRANDS = "/external/v1/brands"
EXTERNAL_ORDERS = "/external/v1/orders"
EXTERNAL_INVOICES = "/external/v1/invoices"
EXTERNAL_INVOICE_DETAILS = "/external/v1/invoiceDetails"
EXTERNAL_CITIES = "/external/v1/cities"
EXTERNAL_CONTACTS = "/external/v1/contacts"
EXTERNAL_REFERENCES = "/external/v1/references"
EXTERNAL_ORDER_DETAILS = "/external/v1/orderDetails"
API_KEYS = "/api-keys"

# Allow-list esperada bajo /external/v1 (§4.2 capa codigo): JAMAS
# user, role, token, budget, query, photo (AC-10).
FORBIDDEN_MODULES = ("user", "role", "token", "budget",
                     "collaborator", "query", "photo")

# Superficie esperada: customer/contact/order/orderDetail (R/W) +
# 9 modulos read-only (expansion §4.3/D9), lista + detalle por
# modulo (order/orderDetail con POST/PUT adicional).
EXPECTED_EXTERNAL_PATHS = {
    "/external/v1/customers",
    "/external/v1/customers/{id_customer}",
    "/external/v1/brands",
    "/external/v1/brands/{id_brand}",
    "/external/v1/invoices",
    "/external/v1/invoices/{id_invoice}",
    "/external/v1/invoiceDetails",
    "/external/v1/invoiceDetails/{id_invoice_detail}",
    "/external/v1/orders",
    "/external/v1/orders/{id_order}",
    "/external/v1/orderDetails",
    "/external/v1/orderDetails/{id_order_detail}",
    "/external/v1/lines",
    "/external/v1/lines/{id_line}",
    "/external/v1/zones",
    "/external/v1/zones/{id_zone}",
    "/external/v1/collections",
    "/external/v1/collections/{id_collection}",
    "/external/v1/references",
    "/external/v1/references/{id_reference}",
    "/external/v1/contacts",
    "/external/v1/contacts/{id_contact}",
    "/external/v1/cities",
    "/external/v1/cities/{id_city}",
    "/external/v1/departments",
    "/external/v1/departments/{id_department}",
}

TOTAL_TESTS = 22

# ══════════════════════════════════════════════════════════════
# ESTADO GLOBAL
# ══════════════════════════════════════════════════════════════

class TestState:
    def __init__(self):
        self.token = None
        self.headers = {}
        self.passed = 0
        self.failed = 0
        self.skipped = 0
        self.results = []
        self.suffix = ""        # sufijo unico de esta ejecucion
        self.key_ids = {}       # nombre logico -> id (p/ PATCH/DELETE)
        self.key_raws = {}      # nombre logico -> key cruda (p/ header)

state = TestState()

# ══════════════════════════════════════════════════════════════
# UTILIDADES
# ══════════════════════════════════════════════════════════════

def log_test(num: int, total: int, name: str, success, detail: str = ""):
    if success is None:
        status = "[SKIP]"
        state.skipped += 1
    elif success:
        status = "[PASS]"
        state.passed += 1
    else:
        status = "[FAIL]"
        state.failed += 1
    msg = f"[{num}/{total}] {name}... {status}"
    if detail:
        msg += f" ({detail})"
    print(msg)
    state.results.append((name, success, detail))


def api_request(method: str, endpoint: str, auth: bool = True, **kwargs):
    url = f"{BASE_URL}{endpoint}"
    headers = kwargs.pop("headers", None) or (state.headers if auth else {})
    try:
        return requests.request(method, url, headers=headers, timeout=60, **kwargs)
    except Exception as e:
        print(f"  [ERROR] Request exception: {type(e).__name__}: {str(e)[:100]}")
        return None


def skip_if_no_token(num: int, total: int, name: str):
    if state.token is None:
        log_test(num, total, name, None, "sin JWT (login fallo o backend no accesible)")
        return True
    return False


def _key_headers(name):
    raw = state.key_raws.get(name)
    return {"X-API-Key": raw} if raw else None


def create_test_key(name, scopes, rate_limit=None, expires_at=None):
    """POST /api-keys (JWT) -> (id, raw) o (None, None). Registra en
    state.key_ids/key_raws para las pruebas y el cleanup."""
    payload = {"name": f"smoke-ext-{name}-{state.suffix}", "scopes": scopes}
    if rate_limit is not None:
        payload["rate_limit_per_minute"] = rate_limit
    if expires_at is not None:
        payload["expires_at"] = expires_at
    response = api_request("POST", f"{API_KEYS}/", json=payload)
    if response is None or response.status_code != 200:
        detail = (f"status={getattr(response, 'status_code', None)} "
                  f"{getattr(response, 'text', '')[:80]}")
        log_test(4, TOTAL_TESTS, f"Crear key '{name}'", False, detail)
        return None, None
    data = response.json()
    raw = data.get("api_key")
    if not raw or not raw.startswith("crm_"):
        log_test(4, TOTAL_TESTS, f"Crear key '{name}'", False,
                 f"respuesta sin api_key cruda: {sorted(data.keys())}")
        return None, None
    state.key_ids[name] = data["id"]
    state.key_raws[name] = raw
    return data["id"], raw


def _minimal_customer():
    """CustomerCreate minimo (campos required-but-nullable en null,
    document unico por ejecucion). `address` va con valor: la tabla
    real customers tiene la columna NOT NULL (esquema historico)."""
    document = float(int(time.time() * 1000) % 10_000_000_000)
    return {
        "company_name": f"Smoke Ext {int(time.time())}",
        "document": document,
        "email": None,
        "id_origin_type": None,
        "date_started_buying": None,
        "id_store_type": None,
        "address": f"Smoke address {int(time.time())}",
        "id_seller": None,
        "id_seller_origin": None,
        "stores": None,
        "id_city": None,
        "active": True,
        "relevant_details": None,
        "social_media": None,
        "brand_ids": [],
    }


def _cleanup_customer(id_customer):
    """Higiene: borrar el cliente del smoke via DELETE interno (JWT)."""
    if id_customer and state.token:
        api_request("DELETE", f"/customer/{id_customer}")


def _minimal_contact(id_customer, id_role, id_city):
    """ContactCreate minimo (required-but-nullable en null, document
    unico por ejecucion). Gender es IntEnum: 1 = M (app/core/gender)."""
    return {
        "id_customer": id_customer,
        "first_name": f"Smoke {int(time.time())}",
        "last_name": "Ext Contact",
        "document": float(int(time.time() * 1000) % 10_000_000_000),
        "gender": 1,
        "email": None,
        "phone": None,
        "id_role": id_role,
        "birth_date": None,
        "id_city": id_city,
        "relevant_details": None,
        "active": True,
    }


def _cleanup_contact(id_contact):
    """Higiene: borrar el contacto del smoke via DELETE interno (JWT)."""
    if id_contact and state.token:
        api_request("DELETE", f"/contact/{id_contact}")


# ══════════════════════════════════════════════════════════════
# UNIT TESTS (funciones puras de externalAuth, SIN base de datos)
# ══════════════════════════════════════════════════════════════

def unit_tests(num: int = 2, total: int = TOTAL_TESTS):
    """
    (a)/(b) del fallback sin BD: hash_key, generate_api_key,
    parse_scopes, check_rate_limit y require_scope (con un objeto
    fake). Solo necesita importar app.core.externalAuth (requiere
    las variables de entorno de settings; NO requiere BD viva).
    """
    sys.path.insert(0, str(TEST_DIR.parent))
    try:
        from app.core.externalAuth import (
            hash_key, generate_api_key, parse_scopes,
            check_rate_limit, reset_rate_limits, require_scope,
        )
        from fastapi import HTTPException
    except Exception as e:
        log_test(num, total, "Unit externalAuth (sin BD)", None,
                 f"import no disponible en este entorno: {type(e).__name__}: "
                 f"{str(e)[:80]}")
        return False

    problems = []

    # hash_key: SHA-256 hex conocido
    if hash_key("abc") != ("ba7816bf8f01cfea414140de5dae2223"
                           "b00361a396177a9cb410ff61f20015ad"):
        problems.append("hash_key('abc') != sha256 conocido")
    if len(hash_key("x")) != 64:
        problems.append("hash_key no es hex de 64")

    # generate_api_key: crm_<43>, prefix=raw[:12], hash=sha256(raw)
    raw_a, prefix_a, hash_a = generate_api_key()
    raw_b, _, _ = generate_api_key()
    if not raw_a.startswith("crm_") or len(raw_a) != 47:
        problems.append(f"formato raw inesperado: len={len(raw_a)}")
    if prefix_a != raw_a[:12]:
        problems.append("prefix != raw[:12]")
    if hash_a != hash_key(raw_a) or len(hash_a) != 64:
        problems.append("hash no coincide con hash_key(raw)")
    if raw_a == raw_b:
        problems.append("dos keys generadas iguales (no aleatorias)")

    # parse_scopes: tolerante como COLLAB_VIEW_ROLES
    if parse_scopes("customer=write,brand=read") != {
            "customer": "write", "brand": "read"}:
        problems.append("parse_scopes CSV basico fallo")
    if parse_scopes("") != {} or parse_scopes(None) != {}:
        problems.append("parse_scopes vacio/None no devuelve {}")
    if parse_scopes("customer, brand=read, x=banana, =read, a=WRITE , b = Read") != {
            "brand": "read", "a": "write", "b": "read"}:
        problems.append("parse_scopes tolerante fallo (tokens malformados)")

    # check_rate_limit: ventana deslizante O(1) con now inyectado
    reset_rate_limits()
    if check_rate_limit(999, 2, now=0.0) is not None:
        problems.append("1a request debia pasar")
    if check_rate_limit(999, 2, now=1.0) is not None:
        problems.append("2a request (limite 2) debia pasar")
    retry = check_rate_limit(999, 2, now=2.0)
    if retry is None or not (1 <= retry <= 59):
        problems.append(f"3a request debia 429 con Retry-After 1..59, vino {retry}")
    # ceil(60-2)=58 vs ceil(60-3)=57: decrecimiento determinista
    retry2 = check_rate_limit(999, 2, now=3.0)
    if retry2 is None or retry2 >= retry:
        problems.append(f"Retry-After no decrece dentro de la ventana ({retry} -> {retry2})")
    if check_rate_limit(999, 2, now=61.0) is not None:
        problems.append("ventana deslizante no libero tras 60s")
    reset_rate_limits()

    # require_scope: write implica read; falta de modulo => 403
    class FakeKey:
        def __init__(self, scopes):
            self.scopes = scopes
    key_read = FakeKey("customer=read")
    try:
        require_scope("customer")(key=key_read)
    except HTTPException as e:
        problems.append(f"read otorgado lanzo {e.status_code}")
    try:
        require_scope("customer", write=True)(key=key_read)
        problems.append("write con grant read NO lanzo 403")
    except HTTPException as e:
        if e.status_code != 403:
            problems.append(f"write con grant read lanzo {e.status_code} != 403")
    try:
        require_scope("brand")(key=key_read)
        problems.append("modulo no otorgado NO lanzo 403")
    except HTTPException as e:
        if e.status_code != 403:
            problems.append(f"modulo no otorgado lanzo {e.status_code} != 403")
    try:
        got = require_scope("customer", write=True)(key=FakeKey("customer=write"))
        if got.scopes != "customer=write":
            problems.append("require_scope no devolvio la key")
    except HTTPException:
        problems.append("write otorgado lanzo 403")

    if problems:
        log_test(num, total, "Unit externalAuth (sin BD)", False,
                 "; ".join(problems)[:200])
        return False
    log_test(num, total, "Unit externalAuth (sin BD)", True,
             "hash/generate/parse_scopes/rate-limit/require_scope OK")
    return True


# ══════════════════════════════════════════════════════════════
# PRUEBAS HTTP (backend dev arriba)
# ══════════════════════════════════════════════════════════════

def test_01_login():
    """JWT admin para gestionar /api-keys (USERNAME/PASSWORD de .env_test)."""
    response = api_request("POST", "/login/", auth=False, json={
        "username": USERNAME,
        "password": PASSWORD
    })
    if response is not None and response.status_code == 200:
        data = response.json()
        state.token = data.get("access_token")
        state.headers = {"Authorization": f"Bearer {state.token}"}
        log_test(1, TOTAL_TESTS, "Login admin", True, "JWT obtenido")
        return True
    detail = response.text[:50] if response is not None else "Connection error"
    log_test(1, TOTAL_TESTS, "Login admin", False, detail)
    return False


def test_03_auth_required():
    """AC-01: sin header => 401; key invalida => 401 (contrato §4.4)."""
    no_header = api_request("GET", EXTERNAL_CUSTOMERS, auth=False,
                            params={"limit": 1})
    no_header_ok = (no_header is not None
                    and no_header.status_code == 401
                    and no_header.json().get("detail") == "API key invalida o ausente")

    invalid = api_request("GET", EXTERNAL_CUSTOMERS, auth=False,
                          headers={"X-API-Key": "crm_esta_key_no_existe"},
                          params={"limit": 1})
    invalid_ok = (invalid is not None
                  and invalid.status_code == 401
                  and invalid.json().get("detail") == "API key invalida o ausente")

    if no_header_ok and invalid_ok:
        log_test(3, TOTAL_TESTS, "Auth required (AC-01)", True,
                 "sin header=401, key invalida=401")
        return True
    log_test(3, TOTAL_TESTS, "Auth required (AC-01)", False,
             f"sin_header={getattr(no_header, 'status_code', None)}, "
             f"invalida={getattr(invalid, 'status_code', None)}")
    return False


def test_04_create_keys():
    """Setup: crea las 6 keys del smoke via POST /api-keys (AC-09:
    la respuesta de creacion muestra la key cruda UNA vez)."""
    if skip_if_no_token(4, TOTAL_TESTS, "Crear keys de prueba"):
        return
    state.suffix = str(int(time.time()))
    created = {}
    # La key main concentra, ademas de customer/brand, los scopes de
    # la expansion read-only (spec 4.3/D9) usados por los tests 16-19
    # y 21, MAS los scopes write de order/orderDetail para el
    # roundtrip de escritura del test 22.
    created["main"] = create_test_key(
        "main",
        "customer=write,brand=read,order=write,orderDetail=write,"
        "reference=read,invoice=read,invoiceDetail=read,city=read,"
        "contact=write")
    created["read"] = create_test_key(
        "read", "customer=read")
    created["brand"] = create_test_key(
        "brand", "brand=read")
    created["rate"] = create_test_key(
        "rate", "customer=read", rate_limit=2)
    created["expired"] = create_test_key(
        "expired", "customer=read", expires_at="2020-01-01T00:00:00")
    created["inactive"] = create_test_key(
        "inactive", "customer=read")

    if all(v[0] is not None for v in created.values()):
        log_test(4, TOTAL_TESTS, "Crear keys de prueba", True,
                 "6 keys: main(write+expansion), read, brand, "
                 "rate(2/min), expired(2020), inactive")
        return True
    log_test(4, TOTAL_TESTS, "Crear keys de prueba", False,
             "algun POST /api-keys fallo (ver lineas previas)")
    return False


def test_05_valid_key_list():
    """AC-02: key customer=write => GET lista 200 paginada; limit>100 => 422."""
    headers = _key_headers("main")
    if headers is None:
        log_test(5, TOTAL_TESTS, "Valid key + pagination (AC-02)", None,
                 "key main no disponible (setup fallo)")
        return

    response = api_request("GET", EXTERNAL_CUSTOMERS, auth=False,
                           headers=headers, params={"limit": 1})
    if response is None or response.status_code != 200:
        log_test(5, TOTAL_TESTS, "Valid key + pagination (AC-02)", False,
                 f"status={getattr(response, 'status_code', None)}")
        return False
    data = response.json()
    problems = []
    if not isinstance(data, list):
        problems.append("respuesta no es lista")
    elif len(data) > 1:
        problems.append(f"limit=1 devolvio {len(data)} items")

    over = api_request("GET", EXTERNAL_CUSTOMERS, auth=False,
                       headers=headers, params={"limit": 101})
    if over is None or over.status_code != 422:
        problems.append(f"limit=101 debia 422, vino {getattr(over, 'status_code', None)}")

    if problems:
        log_test(5, TOTAL_TESTS, "Valid key + pagination (AC-02)", False,
                 "; ".join(problems)[:200])
        return False
    log_test(5, TOTAL_TESTS, "Valid key + pagination (AC-02)", True,
             f"200 con {len(data)} item(s); limit=101 => 422")
    return True


def test_06_scope_insufficient():
    """AC-03: key brand=read (sin customer) => GET customers => 403."""
    headers = _key_headers("brand")
    if headers is None:
        log_test(6, TOTAL_TESTS, "Scope insuficiente (AC-03)", None,
                 "key no disponible")
        return
    response = api_request("GET", EXTERNAL_CUSTOMERS, auth=False,
                           headers=headers, params={"limit": 1})
    ok = (response is not None and response.status_code == 403
          and response.json().get("detail") == "Scope insuficiente para este recurso")
    log_test(6, TOTAL_TESTS, "Scope insuficiente (AC-03)", ok,
             f"status={getattr(response, 'status_code', None)}")


def test_07_write_forbidden():
    """AC-04: key customer=read => POST customers => 403."""
    headers = _key_headers("read")
    if headers is None:
        log_test(7, TOTAL_TESTS, "Write sin permiso (AC-04)", None,
                 "key no disponible")
        return
    response = api_request("POST", EXTERNAL_CUSTOMERS, auth=False,
                           headers=headers, json=_minimal_customer())
    ok = (response is not None and response.status_code == 403
          and response.json().get("detail") == "Scope insuficiente para este recurso")
    log_test(7, TOTAL_TESTS, "Write sin permiso (AC-04)", ok,
             f"status={getattr(response, 'status_code', None)}")


def test_08_write_roundtrip():
    """AC-05: key customer=write => POST crea, GET detalle 200, PUT actualiza.
    Limpia el cliente creado con el DELETE interno (JWT)."""
    headers = _key_headers("main")
    if headers is None:
        log_test(8, TOTAL_TESTS, "Write roundtrip (AC-05)", None,
                 "key no disponible")
        return
    created_payload = _minimal_customer()

    post = api_request("POST", EXTERNAL_CUSTOMERS, auth=False,
                       headers=headers, json=created_payload)
    if post is None or post.status_code != 200:
        log_test(8, TOTAL_TESTS, "Write roundtrip (AC-05)", False,
                 f"POST status={getattr(post, 'status_code', None)} "
                 f"{getattr(post, 'text', '')[:80]}")
        return False
    id_customer = post.json().get("id_customer")
    if not id_customer:
        log_test(8, TOTAL_TESTS, "Write roundtrip (AC-05)", False,
                 "POST 200 sin id_customer")
        return False

    detail = api_request("GET", f"{EXTERNAL_CUSTOMERS}/{id_customer}",
                         auth=False, headers=headers)
    if detail is None or detail.status_code != 200:
        log_test(8, TOTAL_TESTS, "Write roundtrip (AC-05)", False,
                 f"GET detalle status={getattr(detail, 'status_code', None)}")
        _cleanup_customer(id_customer)
        return False

    updated_payload = dict(created_payload)
    updated_payload["company_name"] = f"Smoke Ext Upd {int(time.time())}"
    put = api_request("PUT", f"{EXTERNAL_CUSTOMERS}/{id_customer}",
                      auth=False, headers=headers, json=updated_payload)
    ok_put = (put is not None and put.status_code == 200
              and put.json().get("company_name") == updated_payload["company_name"])

    _cleanup_customer(id_customer)
    if not ok_put:
        log_test(8, TOTAL_TESTS, "Write roundtrip (AC-05)", False,
                 f"PUT status={getattr(put, 'status_code', None)}")
        return False
    log_test(8, TOTAL_TESTS, "Write roundtrip (AC-05)", True,
             f"POST+GET+PUT OK sobre id={id_customer} (cliente de prueba eliminado)")
    return True


def test_09_brands_readonly():
    """GET brands 200 (lista paginada + detalle) con key brand=read."""
    headers = _key_headers("brand")
    if headers is None:
        log_test(9, TOTAL_TESTS, "Brands read-only", None,
                 "key no disponible")
        return
    listing = api_request("GET", EXTERNAL_BRANDS, auth=False,
                          headers=headers, params={"limit": 1})
    if listing is None or listing.status_code != 200 or not isinstance(listing.json(), list):
        log_test(9, TOTAL_TESTS, "Brands read-only", False,
                 f"lista status={getattr(listing, 'status_code', None)}")
        return False
    brands = listing.json()
    if brands:
        detail = api_request("GET", f"{EXTERNAL_BRANDS}/{brands[0]['id_brand']}",
                             auth=False, headers=headers)
        if detail is None or detail.status_code != 200:
            log_test(9, TOTAL_TESTS, "Brands read-only", False,
                     f"detalle status={getattr(detail, 'status_code', None)}")
            return False
        log_test(9, TOTAL_TESTS, "Brands read-only", True,
                 f"lista 200 ({len(brands)} item) + detalle 200")
        return True
    log_test(9, TOTAL_TESTS, "Brands read-only", True,
             "lista 200 (sin brands en BD, detalle no aplica)")


def test_10_inactive_key():
    """AC-06: PATCH {is_active:false} => la siguiente request => 403,
    sin reiniciar el backend."""
    headers = _key_headers("inactive")
    id_key = state.key_ids.get("inactive")
    if headers is None or id_key is None:
        log_test(10, TOTAL_TESTS, "Key inactiva tras PATCH (AC-06)", None,
                 "key no disponible")
        return

    before = api_request("GET", EXTERNAL_CUSTOMERS, auth=False,
                         headers=headers, params={"limit": 1})
    patch = api_request("PATCH", f"{API_KEYS}/{id_key}",
                        json={"is_active": False})
    after = api_request("GET", EXTERNAL_CUSTOMERS, auth=False,
                        headers=headers, params={"limit": 1})

    problems = []
    if before is None or before.status_code != 200:
        problems.append(f"antes del PATCH debia 200, vino {getattr(before, 'status_code', None)}")
    if patch is None or patch.status_code != 200 or patch.json().get("is_active") is not False:
        problems.append(f"PATCH debia 200 is_active=false, vino {getattr(patch, 'status_code', None)}")
    if after is None or after.status_code != 403 or after.json().get("detail") != "API key inactiva o expirada":
        problems.append(f"tras PATCH debia 403, vino {getattr(after, 'status_code', None)}")

    log_test(10, TOTAL_TESTS, "Key inactiva tras PATCH (AC-06)",
             not problems, "; ".join(problems)[:200])


def test_11_expired_key():
    """AC-07: key con expires_at vencida => 403."""
    headers = _key_headers("expired")
    if headers is None:
        log_test(11, TOTAL_TESTS, "Key expirada (AC-07)", None,
                 "key no disponible")
        return
    response = api_request("GET", EXTERNAL_CUSTOMERS, auth=False,
                           headers=headers, params={"limit": 1})
    ok = (response is not None and response.status_code == 403
          and response.json().get("detail") == "API key inactiva o expirada")
    log_test(11, TOTAL_TESTS, "Key expirada (AC-07)", ok,
             f"status={getattr(response, 'status_code', None)}")


def test_12_rate_limit():
    """AC-08: key con rate_limit_per_minute=2 => 3a request => 429 + Retry-After."""
    headers = _key_headers("rate")
    if headers is None:
        log_test(12, TOTAL_TESTS, "Rate limit 429 (AC-08)", None,
                 "key no disponible")
        return
    first = api_request("GET", EXTERNAL_CUSTOMERS, auth=False,
                        headers=headers, params={"limit": 1})
    second = api_request("GET", EXTERNAL_CUSTOMERS, auth=False,
                         headers=headers, params={"limit": 1})
    third = api_request("GET", EXTERNAL_CUSTOMERS, auth=False,
                        headers=headers, params={"limit": 1})

    problems = []
    for label, resp in (("1a", first), ("2a", second)):
        if resp is None or resp.status_code != 200:
            problems.append(f"{label} debia 200, vino {getattr(resp, 'status_code', None)}")
    if third is None or third.status_code != 429:
        problems.append(f"3a debia 429, vino {getattr(third, 'status_code', None)}")
    else:
        retry_after = third.headers.get("Retry-After")
        try:
            retry_after = int(retry_after)
            if retry_after < 1:
                problems.append(f"Retry-After no positivo: {retry_after}")
        except (TypeError, ValueError):
            problems.append(f"Retry-After ausente/no numerico: {retry_after!r}")

    log_test(12, TOTAL_TESTS, "Rate limit 429 (AC-08)", not problems,
             "; ".join(problems)[:200] if problems else
             f"1a/2a=200, 3a=429 Retry-After={third.headers.get('Retry-After')}s")


def test_13_masking():
    """AC-09: GET /api-keys nunca expone la key cruda ni el hash;
    /api-keys exige JWT; la cruda SOLO aparece en la respuesta de creacion."""
    if skip_if_no_token(13, TOTAL_TESTS, "Masking /api-keys (AC-09)"):
        return
    import hashlib
    problems = []

    listing = api_request("GET", f"{API_KEYS}/", params={"limit": 100})
    if listing is None or listing.status_code != 200:
        problems.append(f"GET /api-keys status={getattr(listing, 'status_code', None)}")
    else:
        allowed = {"id", "name", "key_prefix", "scopes",
                   "rate_limit_per_minute", "is_active", "expires_at",
                   "created_at", "updated_at"}
        for item in listing.json():
            extra = set(item.keys()) - allowed
            if extra:
                problems.append(f"item {item.get('id')} expone campos: {sorted(extra)}")
                break
        for name, raw in state.key_raws.items():
            if raw in listing.text:
                problems.append(f"la key cruda de '{name}' aparece en el listado")
                break
            if hashlib.sha256(raw.encode()).hexdigest() in listing.text:
                problems.append(f"el hash de '{name}' aparece en el listado")
                break

    no_jwt = api_request("GET", f"{API_KEYS}/", auth=False)
    if no_jwt is None or no_jwt.status_code not in (401, 403):
        problems.append(f"/api-keys sin JWT debia 401/403, vino {getattr(no_jwt, 'status_code', None)}")

    log_test(13, TOTAL_TESTS, "Masking /api-keys (AC-09)", not problems,
             "; ".join(problems)[:200] if problems else
             f"listado enmascarado ({len(state.key_raws)} keys creadas sin "
             f"rastro de cruda/hash); sin JWT => {getattr(no_jwt, 'status_code', None)}")


def test_14_no_regression():
    """AC-10/AC-11: openapi solo monta la allow-list bajo /external/v1
    (customer/contact/order/orderDetail R/W + 9 modulos read-only,
    13 en total) y el JWT interno sigue funcionando."""
    if skip_if_no_token(14, TOTAL_TESTS, "Regresion + allow-list (AC-10/AC-11)"):
        return
    problems = []

    me = api_request("GET", "/login/me/")
    if me is None or me.status_code != 200:
        problems.append(f"GET /login/me/ con JWT status={getattr(me, 'status_code', None)}")

    internal = api_request("GET", "/customer/", params={"limit": 1})
    if internal is None or internal.status_code != 200:
        problems.append(f"GET /customer/ interno status={getattr(internal, 'status_code', None)}")

    try:
        spec = requests.get(f"{BASE_URL}/openapi.json", timeout=30).json()
        external_paths = [p for p in spec.get("paths", {})
                          if p.startswith("/external/v1")]
        if set(external_paths) != EXPECTED_EXTERNAL_PATHS:
            problems.append(f"paths externos inesperados: {sorted(external_paths)}")
        for module in FORBIDDEN_MODULES:
            if any(f"/{module}" in p for p in external_paths):
                problems.append(f"modulo prohibido montado bajo /external/v1: {module}")
    except Exception as e:
        problems.append(f"openapi no accesible: {type(e).__name__}")

    log_test(14, TOTAL_TESTS, "Regresion + allow-list (AC-10/AC-11)",
             not problems, "; ".join(problems)[:200] if problems else
             f"JWT interno OK; /external/v1 = allow-list completa "
             f"({len(EXPECTED_EXTERNAL_PATHS)} paths, 13 modulos)")


# ══════════════════════════════════════════════════════════════
# EXPANSION READ-ONLY (spec §4.3, adaptadores explicitos D9)
# ══════════════════════════════════════════════════════════════

def _check_expansion_module(num: int, name: str, path: str, id_field: str):
    """
    Patron comun de la expansion read-only: 200 con la key main
    (scope otorgado; paginacion limit<=100 como AC-02), detalle por
    id cuando hay datos (como test_09) y 403 "Scope insuficiente"
    con la key read (solo tiene customer=read, AC-03 por modulo).

    No prueba los 10 modulos uno por uno: cubre los patrones
    (listado con access_type de servicio, listado global de
    details, catalogo simple).
    """
    headers = _key_headers("main")
    read_headers = _key_headers("read")
    if headers is None or read_headers is None:
        log_test(num, TOTAL_TESTS, name, None,
                 "key no disponible (setup fallo)")
        return None

    listing = api_request("GET", path, auth=False,
                          headers=headers, params={"limit": 1})
    if (listing is None or listing.status_code != 200
            or not isinstance(listing.json(), list)):
        log_test(num, TOTAL_TESTS, name, False,
                 f"lista status={getattr(listing, 'status_code', None)}")
        return False

    problems = []
    rows = listing.json()
    if len(rows) > 1:
        problems.append(f"limit=1 devolvio {len(rows)} items")
    if rows:
        detail = api_request("GET", f"{path}/{rows[0][id_field]}",
                             auth=False, headers=headers)
        if detail is None or detail.status_code != 200:
            problems.append(
                f"detalle status={getattr(detail, 'status_code', None)}")

    denied = api_request("GET", path, auth=False,
                         headers=read_headers, params={"limit": 1})
    if (denied is None or denied.status_code != 403
            or denied.json().get("detail") != "Scope insuficiente para este recurso"):
        problems.append(
            f"sin scope debia 403, vino {getattr(denied, 'status_code', None)}")

    log_test(num, TOTAL_TESTS, name, not problems,
             "; ".join(problems)[:200] if problems else
             f"lista 200 ({len(rows)} item) + detalle "
             f"{'OK' if rows else 'n/a (sin datos)'}; sin scope => 403")
    return True


def test_16_orders():
    """Expansion: order — listado con access_type de servicio (D2,
    id_user=None + 'all') y detalle por id (spec §4.3)."""
    _check_expansion_module(16, "External orders (expansion)",
                           EXTERNAL_ORDERS, "id_order")


def test_17_invoices():
    """Expansion: invoice — mismo patron de access_type de servicio
    que order (spec §4.3)."""
    _check_expansion_module(17, "External invoices (expansion)",
                           EXTERNAL_INVOICES, "id_invoice")


def test_18_invoice_details():
    """Expansion: invoiceDetail — listado GLOBAL (misma forma interna
    que GET /invoice_detail/), sin listado por padre (spec §4.3)."""
    _check_expansion_module(18, "External invoiceDetails (expansion)",
                            EXTERNAL_INVOICE_DETAILS, "id_invoice_detail")


def test_19_city_catalog():
    """Expansion: city — patron de catalogo simple (spec §4.3)."""
    _check_expansion_module(19, "External cities (expansion)",
                            EXTERNAL_CITIES, "id_city")


def test_20_contact_write():
    """Contact write (spec 4.3): POST/PUT contacts con la key main
    (contact=write) y 403 con la key read (AC-04 por modulo). FKs
    reales: cliente dedicado via external POST (como test_08), primer
    role interno y primera ciudad externa. Limpia contacto y cliente
    con los DELETE internos (JWT)."""
    headers = _key_headers("main")
    read_headers = _key_headers("read")
    if headers is None or read_headers is None:
        log_test(20, TOTAL_TESTS, "Contact write (expansion)", None,
                 "key no disponible (setup fallo)")
        return

    roles = api_request("GET", "/role/", params={"limit": 1})
    cities = api_request("GET", EXTERNAL_CITIES, auth=False,
                         headers=headers, params={"limit": 1})
    id_role = None
    id_city = None
    if (roles is not None and roles.status_code == 200
            and isinstance(roles.json(), list) and roles.json()):
        id_role = roles.json()[0]["id_role"]
    if (cities is not None and cities.status_code == 200
            and isinstance(cities.json(), list) and cities.json()):
        id_city = cities.json()[0]["id_city"]
    if id_role is None or id_city is None:
        log_test(20, TOTAL_TESTS, "Contact write (expansion)", None,
                 f"sin FKs en BD (role={id_role}, city={id_city})")
        return

    customer_payload = _minimal_customer()
    customer = api_request("POST", EXTERNAL_CUSTOMERS, auth=False,
                           headers=headers, json=customer_payload)
    id_customer = None
    if customer is not None and customer.status_code == 200:
        id_customer = customer.json().get("id_customer")
    if id_customer is None:
        log_test(20, TOTAL_TESTS, "Contact write (expansion)", False,
                 f"POST customer fallo: {getattr(customer, 'status_code', None)}")
        return False

    contact_payload = _minimal_contact(id_customer, id_role, id_city)
    id_contact = None
    problems = []
    try:
        denied = api_request("POST", EXTERNAL_CONTACTS, auth=False,
                             headers=read_headers, json=contact_payload)
        if (denied is None or denied.status_code != 403
                or denied.json().get("detail") != "Scope insuficiente para este recurso"):
            problems.append(f"sin write debia 403, vino {getattr(denied, 'status_code', None)}")

        post = api_request("POST", EXTERNAL_CONTACTS, auth=False,
                           headers=headers, json=contact_payload)
        if post is None or post.status_code != 200:
            problems.append(f"POST status={getattr(post, 'status_code', None)} "
                            f"{getattr(post, 'text', '')[:60]}")
        else:
            id_contact = post.json().get("id_contact")
            if not id_contact:
                problems.append("POST 200 sin id_contact")

        if id_contact:
            updated = dict(contact_payload)
            updated["first_name"] = f"Smoke Upd {int(time.time())}"
            put = api_request("PUT", f"{EXTERNAL_CONTACTS}/{id_contact}",
                              auth=False, headers=headers, json=updated)
            if (put is None or put.status_code != 200
                    or put.json().get("first_name") != updated["first_name"]):
                problems.append(f"PUT status={getattr(put, 'status_code', None)}")
    finally:
        _cleanup_contact(id_contact)
        _cleanup_customer(id_customer)

    log_test(20, TOTAL_TESTS, "Contact write (expansion)", not problems,
             "; ".join(problems)[:200] if problems else
             f"POST+PUT OK sobre id={id_contact} (contacto y cliente "
             f"de prueba eliminados)")
    return not problems


def test_21_references():
    """Expansion: reference — catalogo de producto read-only (spec
    §4.3/D9): lista + detalle con reference=read (main) y 403 con
    la key read (sin scope). Las plantillas Excel y los bulk
    upload/delete del router interno NO se montan (patron D9)."""
    _check_expansion_module(21, "External references (expansion)",
                            EXTERNAL_REFERENCES, "id_reference")


def _minimal_order(id_customer_trip, id_seller, id_payment_method):
    """OrderCreate minimo (spec §6.7, contrato interno exacto):
    QUIRK — el consumidor suministra id_order (campo requerido
    gt=0; 409 si ya existe). Fechas ISO de hoy."""
    return {
        "id_order": int(time.time()) % 100_000_000,
        "id_customer_trip": id_customer_trip,
        "id_seller": id_seller,
        "date_order": time.strftime("%Y-%m-%d"),
        "id_payment_method": id_payment_method,
        "total_quantities": 2,
        "system_quantities": None,
        "total_without_tax": 2000,
        "total_with_tax": 2360,
        "delivery_date": time.strftime("%Y-%m-%d"),
    }


def _cleanup_order(id_order, id_order_detail):
    """Higiene: borrar el order_detail y el order del smoke via los
    DELETE internos (JWT). Path/query exactos del router interno
    (app/api/order.py): DELETE /order_detail/{id} primero y luego
    DELETE /order/{id_order}?with_details=true (crud.delete_order)."""
    if not (state.token and id_order):
        return
    if id_order_detail:
        api_request("DELETE", f"/order_detail/{id_order_detail}")
    api_request("DELETE", f"/order/{id_order}",
                params={"with_details": True})


def test_22_order_write():
    """Order/orderDetail write (spec 4.3, D9): POST/PUT orders con
    order=write y POST/PUT orderDetails con orderDetail=write (key
    main); 403 con la key read (solo customer=read). FKs reales:
    customer_trip/seller/payment_method copiados del primer order
    de la BD (SKIP sin orders, como contact sin FKs) e id_brand del
    primer brand externo (SKIP sin brands). Limpia con los DELETE
    internos (JWT): /order_detail/{id} y /order/{id_order} con
    with_details=true."""
    headers = _key_headers("main")
    read_headers = _key_headers("read")
    if headers is None or read_headers is None:
        log_test(22, TOTAL_TESTS, "Order write (expansion)", None,
                 "key no disponible (setup fallo)")
        return

    # FKs reales del primer order (crud.create_order valida
    # customer_trip y seller; payment_method viaja como viene).
    listing = api_request("GET", EXTERNAL_ORDERS, auth=False,
                          headers=headers, params={"limit": 1})
    if (listing is None or listing.status_code != 200
            or not isinstance(listing.json(), list) or not listing.json()):
        log_test(22, TOTAL_TESTS, "Order write (expansion)", None,
                 "sin orders en BD (FKs customer_trip/seller/"
                 "payment_method no verificables)")
        return
    sample = listing.json()[0]
    id_customer_trip = sample["id_customer_trip"]
    id_seller = sample["id_seller"]
    id_payment_method = sample["id_payment_method"]

    # id_brand real (primer brand externo). crud.create_order_detail
    # NO valida FKs (leido: inserta el model_dump tal cual), pero el
    # smoke no deja filas huerfanas: SKIP si no hay brands.
    brands = api_request("GET", EXTERNAL_BRANDS, auth=False,
                         headers=headers, params={"limit": 1})
    if (brands is None or brands.status_code != 200
            or not isinstance(brands.json(), list) or not brands.json()):
        log_test(22, TOTAL_TESTS, "Order write (expansion)", None,
                 "sin brands en BD (id_brand no disponible)")
        return
    id_brand = brands.json()[0]["id_brand"]

    order_payload = _minimal_order(
        id_customer_trip, id_seller, id_payment_method)
    id_order = None
    id_order_detail = None
    problems = []
    try:
        # a) key read (solo customer=read) => POST orders => 403
        denied = api_request("POST", EXTERNAL_ORDERS, auth=False,
                             headers=read_headers, json=order_payload)
        if (denied is None or denied.status_code != 403
                or denied.json().get("detail") != "Scope insuficiente para este recurso"):
            problems.append(
                f"sin write debia 403, vino {getattr(denied, 'status_code', None)}")

        # b) POST orders (main) => 200 (QUIRK: id_order lo pone el
        # consumidor; 409 si ya existe)
        post = api_request("POST", EXTERNAL_ORDERS, auth=False,
                           headers=headers, json=order_payload)
        if post is None or post.status_code != 200:
            problems.append(
                f"POST order status={getattr(post, 'status_code', None)} "
                f"{getattr(post, 'text', '')[:60]}")
        else:
            id_order = post.json().get("id_order")
            if not id_order:
                problems.append("POST 200 sin id_order")

        # c) PUT orders/{id_order} cambiando delivery_date => 200
        if id_order:
            updated = dict(order_payload)
            updated["delivery_date"] = time.strftime(
                "%Y-%m-%d", time.localtime(time.time() + 86400))
            put = api_request("PUT", f"{EXTERNAL_ORDERS}/{id_order}",
                              auth=False, headers=headers, json=updated)
            if (put is None or put.status_code != 200
                    or put.json().get("delivery_date") != updated["delivery_date"]):
                problems.append(
                    f"PUT order status={getattr(put, 'status_code', None)}")

        # d) POST orderDetails (main) con el id_order creado
        if id_order:
            detail_payload = {
                "id_order": id_order,
                "product": f"Smoke product {int(time.time()) % 10_000}",
                "description": "Smoke ext description",
                "color": "Smoke color",
                "size": "M",
                "id_brand": id_brand,
                "gender": 1,
                "unit_value": 1000.0,
                "quantity": 2,
                "value_without_tax": 2000.0,
                "value_with_tax": 2360.0,
            }
            post_detail = api_request(
                "POST", EXTERNAL_ORDER_DETAILS, auth=False,
                headers=headers, json=detail_payload)
            if post_detail is None or post_detail.status_code != 200:
                problems.append(
                    f"POST orderDetail status="
                    f"{getattr(post_detail, 'status_code', None)} "
                    f"{getattr(post_detail, 'text', '')[:60]}")
            else:
                id_order_detail = post_detail.json().get("id_order_detail")
                if not id_order_detail:
                    problems.append("POST orderDetail 200 sin id_order_detail")

        # e) PUT orderDetails/{id} cambiando quantity=3. Leido el
        # CRUD: update_order_detail NO valida consistencia aritmetica
        # (setattr + commit), basta el payload completo con la
        # cantidad nueva.
        if id_order_detail:
            updated_detail = dict(detail_payload)
            updated_detail["quantity"] = 3
            put_detail = api_request(
                "PUT", f"{EXTERNAL_ORDER_DETAILS}/{id_order_detail}",
                auth=False, headers=headers, json=updated_detail)
            if (put_detail is None or put_detail.status_code != 200
                    or put_detail.json().get("quantity") != 3):
                problems.append(
                    f"PUT orderDetail status="
                    f"{getattr(put_detail, 'status_code', None)}")
    finally:
        _cleanup_order(id_order, id_order_detail)

    log_test(22, TOTAL_TESTS, "Order write (expansion)", not problems,
             "; ".join(problems)[:200] if problems else
             f"POST+PUT order id={id_order} y detail "
             f"id={id_order_detail} OK (filas de prueba eliminadas "
             f"via DELETE interno)")
    return not problems


def test_15_cleanup():
    """Higiene: revocar (DELETE) todas las keys creadas por el smoke."""
    if skip_if_no_token(15, TOTAL_TESTS, "Cleanup keys"):
        return
    deleted = 0
    for name, key_id in list(state.key_ids.items()):
        response = api_request("DELETE", f"{API_KEYS}/{key_id}")
        if response is not None and response.status_code == 200:
            deleted += 1
            del state.key_ids[name]
    remaining = len(state.key_ids)
    log_test(15, TOTAL_TESTS, "Cleanup keys", remaining == 0,
             f"{deleted} keys eliminadas, {remaining} sin borrar")


# ══════════════════════════════════════════════════════════════
# MAIN
# ══════════════════════════════════════════════════════════════

def main():
    print("=" * 60)
    print("External API Smoke Tests (spec backend.03_00, Fase 1 + "
          "expansion read-only y write)")
    print("=" * 60)
    print(f"Base URL: {BASE_URL}")
    print(f"User:     {USERNAME}")
    print()

    # Unit tests de las funciones puras corren SIEMPRE (no requieren BD)
    unit_tests(2, TOTAL_TESTS)

    # Prechecar accesibilidad: si el backend esta abajo, el resto es
    # SKIP (exit 2) — igual que el smoke de upload-status
    try:
        requests.get(f"{BASE_URL}/openapi.json", timeout=5)
    except Exception as e:
        print(f"Backend no accesible en {BASE_URL} ({type(e).__name__}).")
        print("Levanta el entorno: docker compose -f docker-compose-dev.yaml up")
        print("Las pruebas HTTP se marcan como SKIP (exit code 2).")
        for num in range(3, TOTAL_TESTS + 1):
            log_test(num, TOTAL_TESTS, f"HTTP test {num}", None, "backend no accesible")
        return 2

    tests = [
        test_01_login,
        test_03_auth_required,
        test_04_create_keys,
        test_05_valid_key_list,
        test_06_scope_insufficient,
        test_07_write_forbidden,
        test_08_write_roundtrip,
        test_09_brands_readonly,
        test_10_inactive_key,
        test_11_expired_key,
        test_12_rate_limit,
        test_13_masking,
        test_14_no_regression,
        test_16_orders,
        test_17_invoices,
        test_18_invoice_details,
        test_19_city_catalog,
        test_20_contact_write,
        test_21_references,
        test_22_order_write,
        test_15_cleanup,
    ]

    for test_func in tests:
        try:
            test_func()
        except Exception as e:
            print(f"  [ERROR] {test_func.__name__}: {e}")
            state.failed += 1

    print()
    print("=" * 60)
    print(f"Results: {state.passed}/{TOTAL_TESTS} passed, "
          f"{state.failed} failed, {state.skipped} skipped")
    if state.failed > 0:
        print("Failed tests:")
        for name, success, detail in state.results:
            if success is False:
                print(f"  - {name}: {detail}")
    print("=" * 60)

    return 0 if state.failed == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
