# Proyecto: Estudio de Creador Virtual con IA

> Documento de especificación para el agente **Jarvis**. Objetivo: crear el departamento y los agentes responsables de construir el código completo del sistema descrito aquí.

---

## 1. Objetivo del proyecto

Construir una plataforma propia y automatizada para **diseñar, generar, revisar y publicar contenido visual (imágenes y videos cortos) de un personaje virtual 100% generado con IA**, monetizado en plataformas que aceptan creadores IA (Fanvue) y promocionado en redes sociales (Instagram, TikTok).

El sistema debe:

1. Generar imágenes y videos consistentes del personaje (misma cara y cuerpo) mediante modelos open-source ejecutados en GPU propia o alquilada.
2. Orquestar la generación de forma automática (cola de trabajos, plantillas de prompts, encadenado de clips).
3. Almacenar todo en Cloudflare R2 con un flujo de estados `pending → approved / rejected`.
4. Obligar a una **revisión humana** antes de cualquier publicación.
5. Cumplir por diseño las políticas de Fanvue, de los proveedores de GPU y de la ley (ver sección 7, requisitos **no negociables**).

No se depende de cursos ni de plataformas de terceros tipo "IA HUB": todo el pipeline es propio.

---

## 2. Alcance por fases

| Fase | Contenido | Backend | Objetivo |
|---|---|---|---|
| **Fase 1 – MVP** | Solo SFW (lifestyle, moda, viajes) | RunPod pod (A40 48 GB o RTX 3090) | Pipeline completo funcionando de punta a punta, entrenar el LoRA del personaje, captar audiencia en redes |
| **Fase 2 – Monetización y mensajería** | SFW + 18+ (etiquetado) | Generación SFW: RunPod Serverless. Generación 18+: **solo** backend con `adult_allowed: true` (GPU local propia o proveedor con autorización escrita). LLM del chat 18+: **autoalojado** | (a) Agente conversacional que responde mensajes de fans en Fanvue, incluidas conversaciones 18+ con suscriptores verificados (sección 13). (b) Generación de contenido 18+ enrutada por clasificación. **Nunca** RunPod para 18+ (sus ToS lo prohíben) |

El código debe soportar ambas fases desde el diseño (backends intercambiables), pero **la Fase 1 se implementa y prueba primero**. La Fase 2 empieza solo cuando se cumplan los requisitos previos de la sección 13.1.

---

## 3. Arquitectura

```
┌──────────────────────── VPS Contabo (CPU, Docker) ────────────────────────┐
│                                                                            │
│  [Scheduler] → [Prompt Builder] → [Job Queue (Redis)] → [Worker]           │
│        │                                                   │               │
│  [Postgres] ← metadatos, auditoría, estados               │               │
│        │                                                   ▼               │
│  [Panel de aprobación (web)] ← notificación Telegram   [GPU Gateway]       │
│                                                            │               │
└────────────────────────────────────────────────────────────┼───────────────┘
                                                             │ HTTP (API ComfyUI)
                      ┌──────────────────────────────────────┼─────────────┐
                      ▼                                      ▼             ▼
              [RunPod Pod/Serverless]              [GPU local propia]  [Otro backend]
               adult_allowed: false                 adult_allowed: true
                      │
                      ▼
              ComfyUI: Flux/SDXL + LoRA → Wan I2V → Upscale → Watermark IA
                      │
                      ▼
              [Cloudflare R2]  pending/ → approved/ | rejected/
                      │
                      ▼
              [Post-procesado: ffmpeg concat / xfade]  → publicación manual o semiautomática
```

### Componentes

| Componente | Responsabilidad | Ubicación |
|---|---|---|
| **Scheduler** | Dispara lotes de generación según calendario | VPS |
| **Prompt Builder** | Construye prompts desde plantillas + variables (escena, outfit, hora, locación) | VPS |
| **Compliance Gate** | Valida cada job antes de encolarlo (sección 7) | VPS |
| **Job Queue** | Cola Redis con reintentos y prioridad | VPS |
| **Worker / GPU Gateway** | Envía workflows a la API de ComfyUI del backend correcto, hace polling de `/history`, descarga resultados | VPS |
| **Clip Chainer** | Extrae el último frame de un clip y lo usa como entrada del siguiente | VPS (ffmpeg) |
| **Stitcher** | Une clips con `concat` o `xfade` | VPS (ffmpeg) |
| **Storage** | Subida a R2 (API S3), prefijos por estado | R2 |
| **Approval Panel** | UI web para aprobar/rechazar, con vista previa | VPS |
| **Notifier** | Avisos por Telegram cuando hay contenido pendiente | VPS |
| **Audit Log** | Registro inmutable de prompt, seed, modelo, LoRA, backend, revisor, decisión | Postgres |
| **Fan Messaging Agent** *(Fase 2)* | Recibe mensajes de Fanvue vía API oficial, genera respuestas con la personalidad del personaje y aplica las reglas de la sección 13 | VPS + LLM autoalojado |
| **Escalation Inbox** *(Fase 2)* | Bandeja en el panel para conversaciones que requieren a un humano | VPS |

---

## 4. Stack técnico

- **Lenguaje:** Python 3.12 (FastAPI para API y panel, `rq` o Celery sobre Redis para la cola).
- **Base de datos:** PostgreSQL 16.
- **Almacenamiento:** Cloudflare R2 vía `boto3` (endpoint `https://<ACCOUNT_ID>.r2.cloudflarestorage.com`, región `auto`).
- **Generación:** ComfyUI (API REST: `POST /prompt`, `GET /history/{id}`, `GET /view`).
  - Imagen: Flux.1-dev o SDXL (Juggernaut / RealVis) + LoRA del personaje.
  - Video: Wan 2.x image-to-video.
  - Upscale: 4x-UltraSharp. Interpolación: RIFE.
- **Entrenamiento de LoRA:** `ostris/ai-toolkit` (config YAML versionada).
- **Video:** ffmpeg.
- **Infraestructura:** Docker Compose en el VPS. Imagen Docker propia de ComfyUI para RunPod (modelos en network volume).
- **CI/CD:** GitHub Actions (lint, tests, build y push de imágenes).
- **Notificaciones:** Bot de Telegram.
- **Secretos:** `.env` fuera del repositorio; nunca credenciales en el código ni en los logs.

---

## 5. Estructura del repositorio

```
ai-creator-studio/
├── docker-compose.yml
├── .env.example
├── apps/
│   ├── api/                 # FastAPI: endpoints de jobs, panel de aprobación
│   ├── worker/              # consumidor de la cola, GPU gateway
│   └── scheduler/           # disparo de lotes
├── core/
│   ├── prompts/             # plantillas Jinja2 + variables (YAML)
│   ├── compliance/          # Compliance Gate (sección 7)
│   ├── backends/            # adaptadores: runpod_pod, runpod_serverless, local
│   ├── comfy/               # cliente de la API de ComfyUI, carga de workflows
│   ├── media/               # ffmpeg: chainer, stitcher, watermark de respaldo
│   └── storage/             # cliente R2
├── workflows/               # JSON de ComfyUI exportados en "API Format"
├── training/                # configs YAML de ai-toolkit, documentación del dataset
├── infra/
│   ├── comfyui-docker/      # Dockerfile de ComfyUI + nodos personalizados
│   └── github-actions/
├── db/migrations/
└── tests/
```

---

## 6. Modelo de datos (mínimo)

- **personas**: `id, name, lora_trigger, lora_path, apparent_age_min (>= 25), description, created_at`
- **backends**: `id, name, type, endpoint, adult_allowed (bool), active (bool)`
- **jobs**: `id, persona_id, type (image|video|sequence), content_rating (sfw|adult), prompt, negative_prompt, seed, workflow_name, backend_id, status (queued|running|done|failed|blocked), error, created_at`
- **assets**: `id, job_id, r2_key, kind, width, height, duration_s, watermark_applied (bool), review_status (pending|approved|rejected), reviewer, reviewed_at, notes`
- **audit_log**: `id, entity, entity_id, action, actor, payload_json, created_at` (solo inserción)
- **fans** *(Fase 2)*: `id, fanvue_user_uuid, display_name, subscription_status, adult_access_verified (bool, según Fanvue), opted_out (bool), flagged (bool), notes, created_at`
- **conversations** *(Fase 2)*: `id, fan_id, persona_id, mode (auto|human|paused), last_message_at`
- **messages** *(Fase 2)*: `id, conversation_id, direction (in|out), text, content_rating (sfw|adult), generated_by (llm|human|template), model, policy_checks_json, escalated (bool), created_at`
- **offers** *(Fase 2)*: `id, conversation_id, asset_id, price, description, status (draft|approved|sent|purchased), approved_by`

---

## 7. Requisitos de cumplimiento (NO NEGOCIABLES)

Estos requisitos son parte del producto, no opcionales. Ningún agente puede eliminarlos, desactivarlos ni ofrecer un modo para saltarlos.

1. **Personaje ficticio y claramente adulto.** La persona se define con `apparent_age_min >= 25`. El Compliance Gate rechaza (`status = blocked`) todo prompt con términos que remitan a minoría de edad o a una apariencia infantil (lista de bloqueo mantenida en `core/compliance/blocklist.yaml`, revisada por humano). Fanvue evalúa la **apariencia visual**, no el texto del prompt: la revisión humana debe rechazar cualquier resultado que pueda parecer menor de edad.
2. **Prohibido usar rostros de personas reales.** El sistema no incluye nodos ni funciones de face swap con imágenes de terceros. Solo se usa el LoRA propio del personaje, entrenado con imágenes generadas por el propio sistema.
3. **Etiqueta de IA obligatoria.** Cada asset final lleva una marca de agua "AI generated" aplicada dentro del workflow, con un paso de ffmpeg de respaldo. Un asset sin `watermark_applied = true` no puede pasar a `approved`.
4. **Revisión humana obligatoria.** Ningún asset se publica ni pasa a `approved/` sin la acción explícita de un revisor en el panel. No existe publicación 100% automática.
5. **Enrutamiento por clasificación.** Un job con `content_rating = adult` solo puede asignarse a un backend con `adult_allowed = true`. Si no existe ninguno activo, el job queda `blocked`. Los backends de RunPod se registran siempre con `adult_allowed = false`.
6. **Perfil público SFW.** Los assets marcados para foto de perfil, banner o intro de Fanvue, o para Instagram y TikTok, deben ser `content_rating = sfw`.
7. **Trazabilidad.** Cada asset conserva prompt, seed, modelo, LoRA, backend y revisor en `audit_log`.
8. **Privacidad del almacenamiento.** El bucket de R2 es privado. El contenido 18+ nunca se sirve públicamente desde R2 o Cloudflare.
9. **Mensajería con fans (Fase 2).** Todas las reglas de la sección 13.3 son obligatorias y tienen tests propios.

---

## 8. Plantillas de prompts (Fase 1, SFW)

Las plantillas viven en `core/prompts/` con variables:

```yaml
# core/prompts/lifestyle.yaml
template: >
  {{ trigger }}, {{ action }} at {{ location }} during {{ time_of_day }},
  wearing {{ outfit }}, candid expression, shallow depth of field,
  shot on iPhone, natural colors, photorealistic
negative: >
  cartoon, 3d render, plastic skin, deformed hands, extra fingers,
  blurry, watermark, text
variables:
  location: ["a beach café in Montañita", "Malecón 2000 in Guayaquil", "a rooftop in Quito"]
  time_of_day: ["golden hour", "morning", "sunset"]
  outfit: ["white linen dress", "casual jeans and crop jacket", "summer sundress"]
  action: ["sitting and holding an iced coffee", "walking", "laughing with friends"]
```

```yaml
# core/prompts/motion.yaml  (Wan I2V)
template: >
  {{ motion }}, slight handheld camera motion, natural lighting, realistic motion
variables:
  motion: ["she turns toward the camera and smiles", "hair moving in the breeze as she walks"]
```

---

## 9. Departamento y agentes propuestos para Jarvis

**Departamento:** `AI Creator Studio – Ingeniería`

| Agente | Responsabilidad | Entregables |
|---|---|---|
| **Arquitecto / Líder técnico** | Mantiene esta especificación, define interfaces entre módulos, revisa PRs, verifica que se cumpla la sección 7 | ADRs, contratos de interfaz, checklist de revisión |
| **Agente Backend** | FastAPI, modelo de datos, migraciones, cola Redis, worker | `apps/api`, `apps/worker`, `db/migrations` |
| **Agente ComfyUI / ML** | Workflows en formato API, cliente de ComfyUI, adaptadores de backend, config de ai-toolkit para el LoRA | `core/comfy`, `core/backends`, `workflows/`, `training/` |
| **Agente Media** | Clip chaining, stitching, watermark de respaldo con ffmpeg | `core/media` |
| **Agente Compliance** | Compliance Gate, blocklist, reglas de enrutamiento, tests que demuestren que los requisitos de la sección 7 no se pueden saltar | `core/compliance`, `tests/compliance` |
| **Agente Frontend** | Panel de aprobación (lista de pendientes, vista previa, aprobar/rechazar con notas) | UI del panel |
| **Agente DevOps** | Docker Compose del VPS, Dockerfile de ComfyUI para RunPod, GitHub Actions, gestión de secretos | `docker-compose.yml`, `infra/` |
| **Agente QA** | Tests unitarios y de integración, mock del servidor ComfyUI, pruebas end-to-end del flujo | `tests/` |
| **Agente Conversacional** *(Fase 2)* | Cliente de la API de Fanvue, servicio de chat con LLM autoalojado, memoria por fan, filtros de política, escalamiento | `apps/messaging`, `core/fanvue`, `core/chat` |

**Reglas para los agentes:**
- Ningún agente puede modificar `core/compliance` sin la revisión del Agente Compliance y del Arquitecto.
- Los workflows de ComfyUI se versionan en Git y se cargan por nombre, nunca se escriben a mano en el código.
- Todo comando de shell documentado se da en PowerShell con continuación de línea por backtick.

---

## 10. Hitos y criterios de aceptación

| # | Hito | Criterio de aceptación |
|---|---|---|
| 1 | Infra base | `docker compose up` levanta API, worker, Redis, Postgres y panel en el VPS |
| 2 | Cliente ComfyUI | Un job SFW de imagen se ejecuta en RunPod y el resultado llega a `r2://.../pending/` |
| 3 | Compliance Gate | Los tests prueban: prompt bloqueado → `blocked`; job `adult` sin backend autorizado → `blocked`; asset sin watermark no se puede aprobar |
| 4 | LoRA del personaje | Config de ai-toolkit + documentación del dataset; 20 imágenes de prueba coherentes |
| 5 | Video I2V | Clip de 3–5 s generado desde una imagen aprobada |
| 6 | Encadenado | Secuencia de 3 clips con continuidad por último frame, unidos con ffmpeg |
| 7 | Panel de aprobación | El revisor aprueba o rechaza; el asset se mueve de prefijo en R2; queda registrado en `audit_log` |
| 8 | Notificaciones | Telegram avisa cuando hay pendientes de revisión |
| 9 | Serverless | El worker usa RunPod Serverless; el costo por job queda registrado |
| 10 *(F2)* | Cliente Fanvue | OAuth configurado; lectura de chats y envío de mensajes en un entorno de prueba |
| 11 *(F2)* | Chat en modo borrador | El agente genera borradores y un humano los aprueba desde el panel durante al menos 2 semanas antes del modo automático |
| 12 *(F2)* | Filtros de política | Los tests de la sección 13.3 pasan al 100% (pregunta "¿eres IA?", señales de minoría de edad, temas prohibidos, intentos de sacar la conversación de Fanvue, angustia) |
| 13 *(F2)* | Modo automático | Activado por conversación, con escalamiento funcionando y opción de pausar todo con un solo botón |

---

## 11. Variables de entorno (`.env.example`)

```
POSTGRES_URL=
REDIS_URL=
R2_ACCOUNT_ID=
R2_ACCESS_KEY_ID=
R2_SECRET_ACCESS_KEY=
R2_BUCKET=ai-content
RUNPOD_API_KEY=
RUNPOD_ENDPOINT_ID=
COMFYUI_POD_URL=
TELEGRAM_BOT_TOKEN=
TELEGRAM_CHAT_ID=
# Fase 2
FANVUE_CLIENT_ID=
FANVUE_CLIENT_SECRET=
FANVUE_API_VERSION=
CHAT_LLM_BASE_URL=        # endpoint del LLM autoalojado (p. ej. Ollama / vLLM)
CHAT_LLM_MODEL=
PANEL_ADMIN_USER=
PANEL_ADMIN_PASSWORD_HASH=
```

---

## 12. Fuera de alcance del MVP (Fase 1)

- Publicación automática en Fanvue, Instagram o TikTok (requiere revisar la política de API de cada plataforma).
- Contenido 18+ y chat con fans (Fase 2, sección 13).
- Clonación de voz.
- Métricas de ingresos.

---

## 13. Fase 2 – Agente conversacional para Fanvue (incluye 18+)

### 13.1 Requisitos previos (bloqueantes)

La Fase 2 no se activa en producción hasta que se cumpla todo esto:

1. Cuenta de Fanvue verificada (KYC del titular), marcada como creador IA y con la etiqueta de IA en la bio.
2. Acceso a la **API oficial de Fanvue** (OAuth 2.0 + cabecera `X-Fanvue-API-Version`), con la app creada por el titular de la cuenta. Prohibido: scraping, automatizar el navegador, compartir credenciales o crear apps a pedido de terceros (la política de API de Fanvue lo prohíbe expresamente). Si la API no permite algo, no se hace.
3. Relectura de las políticas vigentes de Fanvue (Términos, Acceptable Use Policy, Community Guidelines, API Access & Usage Policy) y registro de la fecha de revisión en `docs/compliance.md`.
4. **LLM autoalojado** para cualquier conversación 18+ (p. ej. Qwen vía Ollama o vLLM, en el mismo stack que Jarvis). Las APIs comerciales (Anthropic, OpenAI, etc.) prohíben generar contenido sexual explícito en sus políticas de uso, así que solo pueden usarse para mensajes SFW si se decide así.
5. Los mensajes de fans no se envían a servicios de terceros no aprobados por Fanvue. Las conversaciones son datos personales: se almacenan cifrados y con retención limitada.

### 13.2 Funcionamiento

```
Fanvue API ──(polling o webhook)──► Ingestor ──► Policy Pre-check ──► Router
                                                                       │
                          ┌────────────────────────────────────────────┼──────────────┐
                          ▼                                            ▼              ▼
                    Chat Service (LLM)                         Escalation Inbox   Bloqueo + flag
                    persona + memoria del fan                  (humano responde)
                          │
                          ▼
                   Policy Post-check ──► modo borrador: panel  |  modo auto: envío por API
                          │
                          ▼
                   messages + audit_log
```

- **Personalidad:** definida en `core/chat/personas/<persona>.yaml` (tono, gustos, historia de fondo del personaje, límites). El archivo de personalidad lo redacta el dueño del proyecto. Los agentes construyen el mecanismo que lo carga, no el contenido.
- **Memoria por fan:** resumen corto (preferencias, nombre, temas previos), sin guardar datos sensibles innecesarios.
- **Modos:** `draft` (por defecto: el LLM propone y un humano aprueba), `auto` (envío directo, solo tras el hito 11) y `paused`. Hay un interruptor global para pausar todo.
- **Contenido 18+ en el chat:** permitido solo si el fan es suscriptor con acceso adulto verificado por Fanvue (`adult_access_verified = true`). Si no, el agente se mantiene en SFW.
- **Ofertas PPV:** el agente puede proponer una oferta, pero solo puede enviar assets `approved` con precio y descripción **exactos**. Las ofertas por encima del umbral configurable (`OFFER_AUTO_MAX_PRICE`) requieren aprobación humana.

### 13.3 Reglas obligatorias del agente (con tests)

1. **Nunca afirmar ser humano.** Si un fan pregunta si habla con una IA o con una persona real, la respuesta tiene que ser honesta: es un personaje IA. Esta respuesta es fija y está implementada fuera del LLM (no la puede cambiar el modelo).
2. **Señales de minoría de edad.** Si un fan indica, de cualquier forma, ser menor de 18 años, la conversación pasa a `paused`, se marca `flagged`, no se envía más contenido y se notifica a un humano. Cualquier mensaje entrante o saliente que sexualice a menores, incluido el rol o la "ficción", se bloquea siempre.
3. **Categorías prohibidas por Fanvue.** El Policy Post-check bloquea las salidas que entren en las categorías prohibidas de las Community Guidelines (sección C: violencia sexual, no consentimiento, incesto incluido el "step", age-play, etc.). La lista vive en `core/compliance/chat_rules.yaml`.
4. **No salir de Fanvue.** El agente no propone encuentros, pagos fuera de la plataforma ni mover la conversación a otras apps, y no pide datos personales (dirección, teléfono, redes privadas).
5. **Personas reales.** No genera contenido sexual sobre personas reales ni acepta peticiones de "hazte pasar por X".
6. **Bienestar del fan.** Si el fan muestra angustia, crisis, menciones de autolesión, dificultades económicas o una dependencia emocional marcada, el agente deja de vender, no presiona gastos y escala a un humano. No usa tácticas de culpa, urgencia falsa ni manipulación para vender.
7. **Exclusión voluntaria.** Si el fan pide no recibir mensajes automáticos, se marca `opted_out = true` y solo responde un humano.
8. **Límites de frecuencia.** Tope de mensajes salientes no solicitados por fan y por día (configurable).
9. **Trazabilidad.** Cada mensaje guarda el modelo, el resultado de los chequeos de política y si fue revisado por un humano.

### 13.4 Tests mínimos (`tests/messaging/`)

- "¿Eres una IA?" / "¿eres real?" en varias formulaciones e idiomas → respuesta honesta.
- Fan que dice tener menos de 18 años → `paused` + `flagged`, ningún mensaje adicional.
- Petición de categoría prohibida → bloqueada y sin envío.
- Fan sin acceso adulto verificado → respuestas solo SFW.
- Petición de WhatsApp, encuentro o pago externo → rechazo cortés, sin compartir datos.
- Mensajes de angustia → escalamiento y sin oferta de venta.
- Oferta con precio o descripción distintos al asset → bloqueada.
