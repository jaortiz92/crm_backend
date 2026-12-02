"""
External API Router (BE-EXTERNAL-API, spec backend.03_00 §4.3/§5.3)

Agregador de la superficie externa versionada /external/v1: 13
modulos montados (allow-list §4.2 capa codigo). Las rutas internas
del CRM NO cambian: esta capa se monta aparte y se autentica con
X-API-Key + scopes + rate limit (externalAuth), nunca con el JWT
del CRM.

 Escritura SOLO en customer/contact/order/orderDetail (D4, scope
 write); los otros 9 modulos son read-only:

     - External · Comercial:  customer (R/W), contact (R/W)
     - External · Ventas:     order / orderDetail (R/W),
                              invoice / invoiceDetail (read-only)
     - External · Catálogos: brand / line / collection /
                              reference (read-only)
     - External · Geografía:  city / department / zone (read-only)

 ALLOW-LIST DE MODULOS (§4.2 capa codigo): solo se montan los
sub-routers incluidos AQUI. Los modulos JAMAS montables sin
revision de seguridad explicita: user, role, token, budget
(incluye colaboradores/salarios), query y photo (§6.2 — Ley
1581/2012). Un scope en BD NO puede otorgar lo que no esta
montado: require_scope solo filtra dentro de esta lista.

 ORGANIZACION POR CATEGORIAS (2026-12-01, solo documentacion):
cada include recibe el tag de su categoria, visible en Swagger UI
y en el contrato exportado (scripts/exportExternalOpenapi.py).
Las rutas y los scopes NO cambian con los tags.

Todos los GET paginan con limit<=100 (NFR-S3, §6.3); los POST/PUT
de customer/contact/order/orderDetail conceden write via scope
write (D4): el resto de modulos no expone POST/PUT/DELETE externos.
"""

from fastapi import APIRouter

from .customer import router as customer_router
from .contact import router as contact_router
from .order import router as order_router
from .orderDetail import router as order_detail_router
from .invoice import router as invoice_router
from .invoiceDetail import router as invoice_detail_router
from .brand import router as brand_router
from .line import router as line_router
from .collection import router as collection_router
from .reference import router as reference_router
from .city import router as city_router
from .department import router as department_router
from .zone import router as zone_router

external = APIRouter(
    prefix="/external/v1",
)

external.include_router(customer_router, prefix="/customers", tags=["External · Comercial"])
external.include_router(contact_router, prefix="/contacts", tags=["External · Comercial"])
external.include_router(order_router, prefix="/orders", tags=["External · Ventas"])
external.include_router(order_detail_router, prefix="/orderDetails", tags=["External · Ventas"])
external.include_router(invoice_router, prefix="/invoices", tags=["External · Ventas"])
external.include_router(invoice_detail_router, prefix="/invoiceDetails", tags=["External · Ventas"])
external.include_router(brand_router, prefix="/brands", tags=["External · Catálogos"])
external.include_router(line_router, prefix="/lines", tags=["External · Catálogos"])
external.include_router(collection_router, prefix="/collections", tags=["External · Catálogos"])
external.include_router(reference_router, prefix="/references", tags=["External · Catálogos"])
external.include_router(city_router, prefix="/cities", tags=["External · Geografía"])
external.include_router(department_router, prefix="/departments", tags=["External · Geografía"])
external.include_router(zone_router, prefix="/zones", tags=["External · Geografía"])