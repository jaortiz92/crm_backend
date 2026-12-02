# Exporta el contrato OpenAPI de la superficie externa (/external/v1) del CRM.
# BE-EXTERNAL-API - spec/backend.03_00_Spec_Backend_external_api.md, seccion 5.5:
#   - Produccion mantiene las docs internas deshabilitadas.
#   - El contrato externo se entrega fuera de banda como spec/openapi-external-v1.json,
#     filtrado a los paths /external/v1/*, los UNICOS schemas que estos
#     referencian (AC-10) y los tags de agrupacion por categorias.
#
# Uso (contenedor dev, ya levantado):
#   docker exec crm_backend_dev python scripts/exportExternalOpenapi.py
# Uso (host, desde crm_backend/ con env vars de .env.development exportadas):
#   venv_backend\Scripts\python.exe scripts\exportExternalOpenapi.py

import json
import sys
from pathlib import Path

# Ejecutable desde host o contenedor sin depender del CWD: raiz del backend en sys.path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

try:
    from app.main import app
except Exception as exc:  # ImportError o fallo de conexion a BD al importar
    sys.exit(
        "No se pudo importar la app: %s\n"
        "Ejecuta desde la raiz del backend con las env vars de .env.development "
        "(o dentro del contenedor dev)." % exc
    )

EXTERNAL_PREFIX = "/external/v1"
# Modulos que NUNCA deben aparecer en el contrato externo (spec 4.2 / AC-10)
FORBIDDEN_PREFIXES = (
    "/users", "/roles", "/login", "/token", "/budget",
    "/api-keys", "/photos", "/queries",
)


def collect_refs(node, refs):
    if isinstance(node, dict):
        for key, value in node.items():
            if key == "$ref" and isinstance(value, str):
                refs.add(value)
            collect_refs(value, refs)
    elif isinstance(node, list):
        for item in node:
            collect_refs(item, refs)


spec = app.openapi()
paths = {
    route: ops
    for route, ops in spec.get("paths", {}).items()
    if route.startswith(EXTERNAL_PREFIX)
}

# Autoverificacion AC-10: la superficie filtrada nunca contiene modulos sensibles
leaked = [
    route
    for route in paths
    if any(route == f or route.startswith(f + "/") for f in FORBIDDEN_PREFIXES)
]
if leaked:
    sys.exit("AC-10 VIOLADO - paths sensibles en la superficie externa: %s" % leaked)

schemas_all = spec.get("components", {}).get("schemas", {})
refs = set()
collect_refs(paths, refs)
# Cierre transitivo: schemas que referencian otros schemas
names = {ref.rsplit("/", 1)[-1] for ref in refs}
while True:
    for name in names:
        collect_refs(schemas_all.get(name, {}), refs)
    current = {ref.rsplit("/", 1)[-1] for ref in refs}
    if current == names:
        break
    names = current
schemas = {name: schemas_all[name] for name in sorted(names) if name in schemas_all}

# Tags de agrupacion por categorias (spec §4.3): solo los usados
# por la superficie externa, con descripciones si el app las
# declara (openapi_tags en app/main.py).
used_tags = set()
for ops in paths.values():
    if isinstance(ops, dict):
        for op in ops.values():
            if isinstance(op, dict):
                for tag in op.get("tags") or []:
                    used_tags.add(tag)
declared = spec.get("tags", [])
tags_meta = [t for t in declared if t.get("name") in used_tags]
missing = used_tags - {t.get("name") for t in tags_meta}
tags_meta += [{"name": name} for name in sorted(missing)]
tags_meta.sort(key=lambda t: t.get("name", ""))

contract = {
    "openapi": spec.get("openapi"),
    "info": {
        "title": "CRM Capratex - API Externa (BE-EXTERNAL-API)",
        "description": (
            "Superficie externa /external/v1 para consumidores first-party. "
            "Autenticacion: header X-API-Key. Contrato de errores: 401 (key ausente/invalida), "
            "403 (inactiva/expirada/scope insuficiente), 429 (rate limit, header Retry-After), "
            "503 (kill-switch). Ver spec/backend.03_00_Spec_Backend_external_api.md."
        ),
        "version": "1.0.0",
    },
    "paths": paths,
    "components": {"schemas": schemas},
    "tags": tags_meta,
}

out_path = Path(__file__).resolve().parent.parent / "spec" / "openapi-external-v1.json"
out_path.write_text(json.dumps(contract, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

print("Contrato externo exportado -> %s" % out_path)
print("Paths (%d):" % len(paths))
for route in sorted(paths):
    print("  %s" % route)
print("Schemas referenciados (%d):" % len(schemas))
for name in schemas:
    print("  #/components/schemas/%s" % name)
print("Tags de agrupacion (%d):" % len(tags_meta))
for t in tags_meta:
    print("  %s" % t.get("name"))
