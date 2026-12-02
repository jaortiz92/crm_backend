# Runbook Backend: Fase 2 de la API Externa - Exposicion segura en produccion (BE-EXTERNAL-API-F2)

**ID:** BE-EXTERNAL-API-F2
**Version:** 1.0 - **Fecha:** 2026-12-02
**Documento padre:** `spec/backend.03_00_Spec_Backend_external_api.md` (secciones 5.4 y 9 Fase 2)
**Audiencia:** equipo de produccion / DevOps

**Estado verificado en el codigo (2026-12-02):**
- Fase 1 + expansiones versionadas en rama `external_api` (2026-12-02): **13 modulos, 26 paths, 22 pruebas** — reference read-only y order/orderDetail R/W anadidos tras el 25d50b6.
- Produccion sirve el backend bajo prefijo `/api/` (nginx -> `http://crm_backend:8000/`); la superficie externa queda en `<base>/external/v1/*`.
- TLS sin cablear: `docker-compose.yaml` (repo raiz) tiene el puerto 443 COMENTADO y monta `nginx/nginx.conf` (HTTP :80). Existe `nginx-production.conf` (repo raiz) ya preparado para `crm.capratex.com` + Let's Encrypt, pero SIN conectar.
- `.env.production`: `ENV=production` (docs OFF por diseno OK), `BACKEND_CORS_ORIGINS` con origenes LAN/HTTP (a revisar), sin variables `EXTERNAL_*` (usan defaults).
- Dockerfile backend: gunicorn con **4 workers** - ver advertencia seccion 6.

---

## 1. Decision previa: URL publica de la API externa (elegir UNA)

| | Opcion A: reusar dominio del CRM | Opcion B: subdominio dedicado |
|---|---|---|
| Base URL para la otra web | `https://crm.capratex.com/api` | `https://api.capratex.com` |
| Trabajo extra | Ninguno (nginx ya enruta `/api/` al backend) | DNS + certificado + server block (3.4) |
| Ventaja | Salida inmediata; un solo certificado | Aislamiento total; escala a mas consumidores |
| Recomendacion | **Para salir YA (consumo server-to-server)** | Mediano plazo (spec padre 5.4) |

En ambas: la otra web llama a `<base>/external/v1/...` con header `X-API-Key`. El consumo server-to-server NO requiere CORS.

## 2. Prerrequisitos

- [ ] Merge de `external_api` en la rama de despliegue del backend.
- [ ] Bump del submodulo en el repo raiz (seccion 7, paso 2).
- [ ] DNS `crm.capratex.com` (y `api.capratex.com` si Opcion B) apuntando al servidor; puerto 443 abierto en firewall/router.
- [ ] Certificado TLS vigente (3.2 si hay que emitirlo).
- [ ] Credenciales admin del CRM para crear la key (seccion 8).

## 3. TLS en nginx (cablear la config ya preparada)

### 3.1 Cambios en docker-compose.yaml (repo raiz) - servicio nginx

```yaml
  nginx:
    # ... igual ...
    ports:
      - "80:80"
      - "443:443"                                                 # <- DESCOMENTAR
    volumes:
      - ./nginx-production.conf:/etc/nginx/conf.d/default.conf:ro  # <- conf TLS (antes nginx/nginx.conf)
      - ./certbot/letsencrypt:/etc/letsencrypt:ro                  # <- NUEVO: certificados
```

`nginx-production.conf` ya tiene 80->301->HTTPS y el server block 443 de crm.capratex.com. Conservar el `client_max_body_size 50M` (plantillas Excel / ETL del modulo presupuesto).

### 3.2 Emitir el certificado (solo si no existe en el servidor; servidor Linux)

```bash
# 1) DNS A: crm.capratex.com -> IP publica del servidor
# 2) Liberar el 80 temporalmente:
docker compose stop nginx
# 3) Emitir a una carpeta persistente del host (la misma que monta el compose):
docker run --rm -p 80:80 \
  -v "$(pwd)/certbot/letsencrypt:/etc/letsencrypt" \
  certbot/certbot certonly --standalone -d crm.capratex.com
#    (Opcion B: anadir -d api.capratex.com, requiere DNS previo)
# 4) Redeployar con la config nueva:
docker compose up -d --build
```

### 3.3 Renovacion automatica (Let's Encrypt caduca a 90 dias)

```bash
# Cron del servidor (ej. /etc/cron.d/certbot-crm), semanal:
0 4 * * 1 root certbot renew --pre-hook "docker stop crm_nginx" --post-hook "docker start crm_nginx"
```

certbot del host renovando sobre la misma carpeta `certbot/letsencrypt` que monta el compose.

### 3.4 Solo Opcion B: server block del subdominio (anadir a nginx-production.conf)

```nginx
server {
    listen 443 ssl;
    server_name api.capratex.com;
    ssl_certificate     /etc/letsencrypt/live/api.capratex.com/fullchain.pem;
    ssl_certificate_key /etc/letsencrypt/live/api.capratex.com/privkey.pem;
    client_max_body_size 10M;
    location / {
        proxy_pass http://crm_backend:8000;   # SIN slash final: preserva /external/v1/*
        proxy_http_version 1.1;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
        proxy_connect_timeout 60s;
        proxy_send_timeout 120s;
        proxy_read_timeout 120s;
    }
}
```

## 4. .env.production (solo estos cambios)

```dotenv
# Mantener ENV=production: las docs (/, /docs, /openapi.json) siguen OFF por diseno.
ENV=production

# CORS: sustituir origenes LAN/HTTP SOLO si la otra web llamara desde el NAVEGADOR.
# El consumo server-to-server no necesita CORS; el frontend Vue se sirve same-origin via nginx.
BACKEND_CORS_ORIGINS=https://otraweb.capratex.com
# (conservar http://localhost,http://192.168.0.3 SOLO si siguen usando pre-produccion LAN)

# Kill-switch y rate limit: explicitos para documentacion operativa (defaults ya funcionan).
EXTERNAL_API_ENABLED=true
EXTERNAL_API_RATE_LIMIT_DEFAULT=60
```

- NO tocar en esta fase: `SECRET_KEY`, `ALGORITHM`, credenciales Microsoft ni `POSTGRES_*`.
- Revisar `FRONTEND_URL` (hoy en http://) y actualizar a https:// si genera enlaces externos.
- Nota de higiene (recomendacion general, no bloqueante): al exponer la API publicamente, verificar que `SECRET_KEY` y la contrasena de BD sean valores fuertes y unicos de produccion (firman los JWT / protegen los datos).

## 5. Endurecimiento opcional de CORS (main.py, solo produccion)

Regla de oro (spec padre 6.8): nunca `*` combinado con `allow_credentials=True`.

```python
app.add_middleware(
    CORSMiddleware,
    allow_origins=origins,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type", "X-API-Key", "Accept"],
)
```

ADVERTENCIA: validar regresion del CRM (login, uploads multipart, etc.) antes de aplicar; si hay duda, dejar los `*` para una fase dedicada de hardening.

## 6. ADVERTENCIA: rate limit con 4 workers

El Dockerfile de produccion corre `gunicorn --workers 4`. El limitador de Fase 1 es en memoria POR PROCESO (spec padre 4.5): cada worker lleva su propia ventana, por lo que el limite efectivo por key es hasta ~4x el configurado.

- **Mitigacion Fase 2 (sin dependencias nuevas):** asignar `rate_limit_per_minute` por key con el multiplicador en mente (ej.: 15 configurado ~ 60 efectivos).
- **Definitiva (Fase 3):** mover el contador a Redis compartido (spec padre 4.5/9).
- Sin impacto en scopes ni auditoria: cada request se valida completa en el worker que la atiende.

## 7. Deploy (orden de ejecucion)

```
1. git -C crm_backend merge external_api             (en la rama de despliegue)
2. Repo raiz: git add crm_backend; git commit -m "chore: bump crm_backend (external-api F1)"
   (stagear SOLO crm_backend: el repo raiz tiene WIP no relacionado que NO debe mezclarse)
3. Ajustar .env.production (seccion 4) y compose/nginx (seccion 3)
4. docker compose up -d --build
5. Verificar tabla nueva:
   docker exec db_crm psql -U postgres -d crm -c "\d api_key"
6. Crear key de produccion (seccion 8) y correr el checklist (seccion 10)
```

## 8. Key de produccion (least privilege)

```bash
# 1) JWT del CRM:
TOKEN=$(curl -s -X POST https://crm.capratex.com/api/login/ \
  -H "Content-Type: application/json" \
  -d '{"username":"<admin>","password":"<password>"}' \
  | python3 -c "import sys,json;print(json.load(sys.stdin)['access_token'])")

# 2) Crear la key - arrancar SOLO con lo que la otra web necesita HOY (lectura):
curl -s -X POST https://crm.capratex.com/api/api-keys/ \
  -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
  -d '{"name":"Web Corporativa","scopes":"customer=read,contact=read,invoice=read,order=read,invoiceDetail=read,orderDetail=read,line=read,zone=read,collection=read,brand=read,city=read,department=read,reference=read","rate_limit_per_minute":15,"expires_at":"2027-03-02T00:00:00"}'
#    -> COPIAR el campo "api_key" (crm_...): se muestra UNICA vez y NO es recuperable.
```

- Escritura (`customer=write`, `contact=write`): solo con justificacion, despues de observar el consumo real.
- `expires_at` = rotacion programada (spec padre 4.1): renovar creando key nueva y revocando la vieja.
- Entrega de la key cruda por canal seguro (gestor de secretos; nunca chat/email en claro).

## 9. Entrega al equipo de la otra web

- Base URL segun Opcion A/B + header `X-API-Key`.
- Contrato: `crm_backend/spec/openapi-external-v1.json` (versionado junto a la spec; regenerable en DEV con `scripts/exportExternalOpenapi.py`). Indicarles fijar la base URL en su cliente/Postman.
- Las docs publicas siguen OFF en produccion (por diseno): entregar el JSON, no habilitar /docs.

## 10. Checklist post-deploy

```bash
BASE=https://crm.capratex.com/api    # Opcion A (Opcion B: https://api.capratex.com)
KEY="<key cruda de produccion>"

# a) HTTP redirige a HTTPS:
curl -sI "http://crm.capratex.com/api/external/v1/customers" | head -1     # -> 301
# b) Sin key -> 401:
curl -s -o /dev/null -w "%{http_code}\n" "$BASE/external/v1/customers"     # -> 401
# c) Con key -> 200 (lista paginada):
curl -s -H "X-API-Key: $KEY" "$BASE/external/v1/customers?limit=5" | head -c 300
# d) Key sin scope -> 403 "Scope insuficiente" (crear key de test sin scopes, probar, revocar)
# e) 429 + Retry-After: key de test con rate_limit_per_minute=5 y burst de ~20 GETs
# f) Docs OFF:
curl -s -o /dev/null -w "%{http_code}\n" "$BASE/openapi.json"              # -> 404
# g) CRM intacto: login y navegacion normal del frontend Vue.
```

## 11. Rollback

- **Kill-switch (no toca el CRM):** `.env.production` -> `EXTERNAL_API_ENABLED=false` -> `docker compose up -d crm_backend` -> `/external` responde 503 mientras el CRM y sus routers internos siguen normales.
- **Revert completo:** `git revert` del merge + redeploy.

## 12. Operacion continua

- Auditoria de accesos externos: `docker logs crm_backend | grep external` (key_prefix, metodo, ruta; spec padre 4.6).
- Rotacion de keys: calendario trimestral (crear nueva -> migrar consumidor -> revocar vieja).
- Ley 1581/2012: los datos personales de clientes que crucen a la otra web requieren base legitima de tratamiento; salarios/colaboradores y credenciales siguen excluidos por diseno (spec padre 6.10).
