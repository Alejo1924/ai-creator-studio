# Contrato: API del panel (`apps/api`, FastAPI)

Dueños: studio-backend (API), studio-frontend (UI). Auth: usuario único del panel (`PANEL_ADMIN_USER` / `PANEL_ADMIN_PASSWORD_HASH`); todas las rutas salvo `/health` requieren sesión. Errores: JSON `{"error": {"code": str, "message": str}}`.

**Prefijo:** todas las rutas cuelgan de `/api` (p. ej. `/api/assets`). Aprobar/rechazar son `approve` y `reject` separados (no existe `/review`). Los códigos 409 de approve/reject incluyen además `already_reviewed`; reject sin notas → `422 notes_required`. Esquema `Asset`: `id, job_id, kind, r2_key, width, height, duration_s, watermark_applied, review_status, reviewer, reviewed_at, notes, content_rating, prompt, seed, model, lora, backend, intended_use, preview_url, created_at`. `intended_use` (`internal|profile_photo|banner|fanvue_intro|instagram|tiktok`, el del job; mismo nombre que la columna en BD) es solo informativo para la UI: el servidor sigue siendo la barrera (`409 destination_not_sfw`). `GET /api/assets` devuelve `{"items":[...],"next_cursor":str|null}`. `preview_url` no se cachea en el cliente.

| Método y ruta | Descripción |
|---|---|
| `GET /health` | `{"status":"ok"}` |
| `POST /jobs` | Crea job. Body: `persona_id, type, content_rating, prompt?, template?, variables?, workflow_name, destination?`. Pasa por Compliance Gate; si bloquea → `201` con `status="blocked"` y `error` (queda en audit_log). |
| `GET /jobs?status=&limit=&cursor=` | Lista paginada. |
| `GET /jobs/{id}` | Detalle + assets. |
| `GET /assets?review_status=pending&limit=&cursor=` | Cola de revisión. |
| `GET /assets/{id}` | Metadatos (prompt, seed, modelo, LoRA, backend, watermark_applied) + `preview_url` prefirmada (≤300 s). |
| `POST /assets/{id}/approve` | Body `{"notes"?: str}`. `reviewer` sale de la sesión, nunca del body. `409 watermark_missing` si `watermark_applied=false`; `409 destination_not_sfw` si aplica. Mueve `pending/`→`approved/` y escribe audit_log. |
| `POST /assets/{id}/reject` | Body `{"notes": str}` (obligatorio). Mueve a `rejected/` y audit_log. |
| `GET /backends` | Lista (solo lectura en MVP). |
| `POST /backends` | Registro; `422 compliance` si `type` runpod_* con `adult_allowed=true`. |

Reglas:
- No existe endpoint que apruebe en lote sin acción individual ni "auto-approve"; no hay publicación automática (§7.4).
- Estados job: `queued|running|done|failed|blocked`; asset: `pending|approved|rejected` (SPEC §6).
- `audit_log` solo inserción: rol de BD de la app sin `UPDATE/DELETE` sobre esa tabla (+ trigger que lo impide).
- Eventos de audit_log mínimos: `job.created`, `job.blocked`, `job.dispatched`, `asset.created` (prompt, seed, modelo, LoRA, backend), `asset.approved|rejected` (actor=reviewer).
- Notificación Telegram al crear asset `pending` (mock hasta configurar).
- OpenAPI generada es la fuente de verdad para studio-frontend; cambios incompatibles requieren aviso a studio-arquitectura.
