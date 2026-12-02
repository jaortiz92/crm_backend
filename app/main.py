# FastApi
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy.orm import configure_mappers
import os

# App
from app.db import engine
from app.models import Base
from app.api import *
from app.settings import settings


Base.metadata.create_all(bind=engine)


# Fix 6 (SECU): Swagger UI completo (estructura de endpoints y schemas)
# vive hoy en "/" y, junto a redoc/openapi.json, se sirve SIN autenticacion.
# En produccion se desactiva por completo; en dev se conserva como esta.
_is_production = settings.ENV.strip().lower() == "production"

# Tags de documentacion de la superficie externa (BE-EXTERNAL-API,
# spec backend.03_00 §4.3): agrupan Swagger UI (dev) y el contrato
# exportado por scripts/exportExternalOpenapi.py. SOLO documentacion:
# las rutas y los scopes NO cambian con los tags.
_EXTERNAL_OPENAPI_TAGS = [
    {"name": "External · Comercial",
     "description": "Clientes y contactos del CRM (scopes customer y contact; escritura solo con scope write)"},
    {"name": "External · Ventas",
     "description": "Ordenes y facturacion con sus detalles (scopes order y orderDetail con escritura opcional via scope write; invoice e invoiceDetail read-only)"},
    {"name": "External · Catálogos",
     "description": "Marcas, lineas, colecciones y referencias de producto (scopes brand, line, collection, reference; read-only)"},
    {"name": "External · Geografía",
     "description": "Ciudades, departamentos y zonas (scopes city, department, zone; read-only)"},
]

if _is_production:
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
else:
    app = FastAPI(
        docs_url="/",
        openapi_tags=_EXTERNAL_OPENAPI_TAGS,
    )

# CORS
origins = settings.BACKEND_CORS_ORIGINS.split(",")

app.add_middleware(
    CORSMiddleware,
    allow_origins=origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Validate Relationships
try:
    configure_mappers()
    print("All mappers are configured correctly.")
except Exception as e:
    print(f"Error in mapper configuration: {e}")

app.include_router(activity)
app.include_router(activity_type)
app.include_router(advance)
app.include_router(area)
app.include_router(brand)
app.include_router(city)
app.include_router(collection)
app.include_router(contact)
app.include_router(credit)
app.include_router(customer)
app.include_router(customer_trip)
app.include_router(department)
app.include_router(invoice)
app.include_router(invoice_detail)
app.include_router(line)
app.include_router(management)
app.include_router(order)
app.include_router(order_detail)
app.include_router(payment_method)
app.include_router(rating)
app.include_router(rating_category)
app.include_router(role)
app.include_router(shipment)
app.include_router(store_type)
app.include_router(origin_type)
app.include_router(task)
app.include_router(user)
app.include_router(token)
app.include_router(photo)
app.include_router(query)
app.include_router(zone)
app.include_router(budget)
app.include_router(line_payment_rule)
app.include_router(reference)
# BE-EXTERNAL-API (backend.03_00 §5.3/§5.4): gestion admin de keys
# (JWT del CRM) + superficie externa /external/v1 (X-API-Key). Los
# ~34 routers internos de arriba quedan INTACTOS (§2.2: regresion
# cero).
app.include_router(api_key)
app.include_router(external)
