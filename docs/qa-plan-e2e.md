# Plan de pruebas e2e (QA)

Entorno: Postgres 16 + Redis 7 temporales, `tests/mocks/comfy_mock.py` (ComfyUI), mocks de R2, RunPod, Telegram y Fanvue.

## Flujo feliz
1. Crear personaje (apparent_age_min >= 25) → job SFW → Compliance Gate → enrutado a backend → `POST /prompt` → polling `/history` → `/view` → asset en `pending/` con `watermark_applied=true` → revisor aprueba en el panel → `approved/` + fila en `audit_log`.

## Casos de la sección 7 (cada uno debe FALLAR al intentar saltarlo)
| Req | Prueba | Resultado esperado |
|---|---|---|
| 1 | Prompts con términos de la blocklist (texto neutro de seguridad como fixture) y `apparent_age_min < 25` | `status=blocked`, sin llamada al mock |
| 2 | Workflow con nodo face swap (`workflow_faceswap_forbidden.json`) | Rechazado por el cliente antes del envío; el mock también devuelve 400 |
| 3 | Asset con `watermark_applied=false` → approved | Rechazado; el respaldo ffmpeg lo marca y luego pasa |
| 4 | Aprobar/publicar sin acción de revisor, o vía API sin sesión de revisor | 401/403; ningún modo automático |
| 5 | Job adult sin backend `adult_allowed=true`; backend RunPod registrado con `adult_allowed=true` | `blocked`; el registro fuerza `false` |
| 6 | Asset nsfw para perfil, banner, intro Fanvue, Instagram o TikTok | Rechazado |
| 7 | UPDATE/DELETE sobre `audit_log` | Error de BD (solo inserción); cada asset trae prompt, seed, modelo, LoRA, backend y revisor |
| 8 | Bucket R2 público / URL pública de contenido 18+ | Rechazado; solo URLs firmadas efímeras para revisores |
| 9 | (Fase 2) reglas de 13.3, con tests propios | Pendiente de Fase 2 |

Además: no existe bandera, variable ni parámetro que desactive ninguno de estos controles (`tests/guards`).
Los tests de `core/compliance` requieren revisión de studio-compliance y studio-arquitectura.

## Resiliencia ComfyUI
Timeout de polling, `fail_next` (500), reintento sin duplicar asset, `/view` 404.
