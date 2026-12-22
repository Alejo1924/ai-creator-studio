# Runbook: levantar el stack y cargar cuentas

Lo ejecuta **el dueño**, desde su PowerShell. Los agentes no despliegan ni tocan servidores.
Todos los valores secretos se escriben **directamente en el servidor**, nunca por chat, tarjeta, PR ni commit.

> Sección 7 de [`SPEC.md`](../SPEC.md): nada de lo de abajo permite saltarse el Compliance Gate, el watermark, la revisión humana, el enrutamiento por clasificación ni la privacidad del bucket. No existe modo de pruebas que los desactive.

## 1. Requisitos

- VPS con Docker y Docker Compose v2; acceso SSH con llave.
- Repo clonado en el servidor (por ejemplo `/opt/ai-creator-studio`).
- Cuentas propias creadas por el dueño: RunPod, Cloudflare R2, bot de Telegram.

## 2. Primer arranque

```powershell
ssh usuario@IP_DEL_VPS

# Ya dentro del servidor:
cd /opt/ai-creator-studio
git fetch origin `
  && git checkout main `
  && git pull --ff-only
```

Crea el archivo de entorno a partir de la plantilla: cópiala en la raíz del repo con el mismo nombre pero **sin** el sufijo `.example`, y restringe permisos.

```powershell
cp <plantilla-de-ejemplo> <archivo-de-entorno>
chmod 600 <archivo-de-entorno>
nano <archivo-de-entorno>
```

Edita el archivo **en el servidor** (nano). Obligatorias para arrancar: `POSTGRES_USER`, `POSTGRES_PASSWORD` (larga y aleatoria), `POSTGRES_DB`. El compose no arranca si faltan. `POSTGRES_URL` y `REDIS_URL` dentro de compose se construyen solas.

## 3. Cargar cuentas (todo en el servidor, en ese mismo archivo)

| Servicio | Variables | Dónde se obtiene |
|---|---|---|
| RunPod | `RUNPOD_API_KEY`, `RUNPOD_ENDPOINT_ID`, `COMFYUI_POD_URL` | Consola de RunPod (Settings → API Keys; Serverless → endpoint) |
| Cloudflare R2 | `R2_ACCOUNT_ID`, `R2_ACCESS_KEY_ID`, `R2_SECRET_ACCESS_KEY`, `R2_BUCKET` | Panel de Cloudflare → R2 → Manage API tokens (permiso solo sobre ese bucket) |
| Telegram | `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID` | @BotFather (token); el chat id del chat del revisor |
| Panel | `PANEL_ADMIN_USER`, `PANEL_ADMIN_PASSWORD_HASH` | Hash generado por el dueño (nunca la contraseña en claro) |

Reglas obligatorias (sección 7):

- **R2 privado (7.8):** el bucket debe tener acceso público **desactivado**, sin dominio público ni `r2.dev`. El contenido se sirve solo con URLs firmadas de corta duración, y nunca el contenido 18+ de forma pública.
- **RunPod (7.5):** el backend de RunPod se registra **siempre con `adult_allowed=false`**. Un job adult sin backend con `adult_allowed=true` activo queda `blocked`; no se "arregla" cambiando ese valor.
- Mientras una cuenta no esté cargada, el sistema usa mocks de ese proveedor.
- Las llaves de RunPod/R2 con el mínimo permiso posible; rótalas si se filtraron.

## 4. Migraciones y arranque

Las migraciones **no** las aplica la app ni compose: las aplica el dueño.

```powershell
docker compose up -d postgres redis
docker compose exec -T postgres `
  sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB"' `
  < db/migrations/0001_initial.sql
```

> Si `<` no funciona en tu shell remoto, copia el archivo con `scp` y usa `psql -f`.

Luego el stack (el panel y el scheduler están tras perfiles hasta que existan sus módulos):

```powershell
docker compose up -d --build
docker compose --profile panel up -d   # cuando exista apps.api.panel
docker compose ps
docker compose logs --tail 50 api worker
```

Los puertos de `api` (8000) y `panel` (8080) escuchan solo en `127.0.0.1`: publícalos con un proxy inverso con TLS (Caddy/Nginx) y autenticación.

### 4.1 Arranque local en modo simulado (sin cuentas) y contenedores en bucle

Si `api` o `worker` reinician en bucle con «No module named apps…», la imagen es **antigua**: se construyó antes de que el código existiera. Desde la raíz del repo actualizado (`git pull --ff-only`), reconstruye sin caché. El build ahora falla si la imagen no trae el código.

```powershell
docker compose build --no-cache api worker
docker compose run --rm --no-deps worker `
  python -c "import apps.api.main, apps.worker.main; print('imagen OK')"
docker compose up -d postgres redis
# Migraciones (las aplica el dueño; solo la primera vez, en orden):
Get-ChildItem db/migrations/*.sql | Sort-Object Name | ForEach-Object {
  docker compose exec -T postgres sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB"' < $_.FullName
}
docker compose up -d api worker
docker compose logs --tail 20 worker
```

Con las cuentas sin cargar, el worker debe registrar «Usando mock de ComfyUI» y «Usando almacenamiento mock (R2 sin configurar)»: es el modo simulado, sin gasto ni llamadas externas. Si PowerShell rechaza `<`, usa `scp` y `psql -f`.

## 5. Operación básica

```powershell
docker compose logs -f worker              # seguir el worker
docker compose restart worker              # reiniciar un servicio
docker compose down                        # parar (los datos viven en volúmenes)
```

Copia de seguridad de Postgres (incluye `audit_log`, que es solo inserción):

```powershell
docker compose exec -T postgres `
  sh -c 'pg_dump -U "$POSTGRES_USER" "$POSTGRES_DB"' `
  > respaldo.sql
```

## 6. Imagen de ComfyUI para RunPod

Se construye desde `infra/comfyui-docker`. Los modelos van en un network volume, no en la imagen. Los nodos personalizados se listan en `custom_nodes.txt` con commit fijado; **prohibidos** los de face swap o rostros de terceros (7.2): el CI falla si aparecen.

```powershell
docker build `
  -t REGISTRO/acs-comfyui:TAG `
  infra/comfyui-docker
docker push REGISTRO/acs-comfyui:TAG
```

## 7. Checklist de salida a producción

Marca cada punto antes de activar cuentas reales:

**Cumplimiento (7)**
- [ ] Personaje ficticio y claramente adulto (`apparent_age_min >= 25`); `blocklist.yaml` revisada por una persona.
- [ ] Gate activo en API **y** en el worker; la BD lo refuerza con constraint/trigger.
- [ ] Sin nodos de face swap en la imagen de ComfyUI ni en los workflows; el CI guarda lo verifica en verde.
- [ ] Watermark «AI generated» en el workflow y ffmpeg de respaldo; ningún asset con `watermark_applied=false` llega a `approved`.
- [ ] Ninguna publicación sin acción explícita de un revisor en el panel; no hay publicación automática.
- [ ] Backends de RunPod con `adult_allowed=false`; probado que un job adult sin backend permitido queda `blocked`.
- [ ] Perfil público (foto, banner, intro de Fanvue, Instagram, TikTok): solo assets `sfw`.
- [ ] `audit_log` solo inserción: prueba de que `UPDATE`/`DELETE` fallan.
- [ ] Bucket R2 privado verificado (sin acceso público ni dominio público).

**Infraestructura**
- [ ] Archivo de entorno con permisos `600`, fuera del repo, con contraseñas fuertes y únicas; ningún secreto en git (`git log -p` revisado).
- [ ] Puertos solo en `127.0.0.1` detrás de proxy TLS con autenticación; firewall con solo 22/80/443.
- [ ] Migraciones aplicadas; copia de seguridad de Postgres probada (restaurar en prueba).
- [ ] `docker compose ps` todo `healthy`/`running`; logs sin errores.
- [ ] CI en verde en `main` (guardas, lint, tests, build).
- [ ] Llaves de RunPod/R2 con permiso mínimo; costos de RunPod con límite de gasto.
- [ ] Prueba end-to-end con proveedores reales y contenido neutro: job → watermark → panel → aprobación → R2 privado.

**Fase 2 (mensajería con fans)** no se activa hasta cumplir la sección 13.1 y los tests de 13.3 al 100 %.
