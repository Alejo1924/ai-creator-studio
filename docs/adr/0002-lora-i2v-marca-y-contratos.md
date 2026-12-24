# ADR 0002 — Marca en el dataset del LoRA y contratos de entrenamiento LoRA e I2V (MH-295 / MH-296)

Estado: aceptado por arquitectura; pendiente de ratificación de compliance y, para el tramo C, del
dueño (por escrito, con nombre). Fecha: 2026-12-24.

## Contexto
- Las candidatas del dataset salen de `step1 --dataset` con la marca «AI generated» ya puesta
  (nodo del workflow, sección 7.3). MH-220 prohíbe conservar copias sin marca.
- Antes del tramo C (entrenar el LoRA) hay que decidir qué hacer con la marca y fijar las
  interfaces que usarán studio-comfy, studio-media y studio-backend.

## Decisión 1 — Marca en el dataset
Se entrena con las imágenes **marcadas, tal como están en `pending/`**, y la región de la marca se
**excluye de la pérdida** con una máscara de grises (loss mask, `mask_path` de ai-toolkit).
Es la combinación de (a) y (b) de la tarjeta, sin recortar ni tocar píxeles.

Descartado, por crear copias sin marca o saltarse 7.3: guardar la copia raw; generar el dataset
sin el nodo de marca; recortar la esquina (copia derivada sin marca).

Condiciones:
1. Verificar en la versión FIJADA de ai-toolkit que `mask_path` existe, se aplica a la pérdida
   (blanco = entrena, negro = ignora) y sigue al redimensionado/bucketing. Si no, se vuelve a
   decidir aquí; nunca se generan copias sin marca.
2. La máscara se calcula con `layout()` de `workflows/comfy_nodes/ai_generated_watermark/stamp.py`
   para el tamaño EXACTO de cada imagen, con un margen de unos píxeles; determinista; el generador
   solo escribe máscaras (`*.mask.png`, en `masks/`) y nunca imágenes del dataset.
3. Caption sin mención a la marca. Las máscaras entran en `hash_dir` del dataset.
4. Tras entrenar, muestras por el workflow con el nodo + revisión humana de marca duplicada o texto
   doblado. Si el LoRA aprende la marca: no se recorta ni se sube nada; se decide de nuevo.

## Decisión 2 — Contrato de entrenamiento LoRA (`core/comfy`)
Módulo nuevo `core/comfy/lora_train.py`. Todo lo externo entra por puertos (Protocols), para que el
modo mock corra sin GPU, sin RunPod y sin BD.

```python
class ModelPinGate(Protocol):          # adaptador de apps/common/model_pin (BD o JSONL)
    def require_confirmed(self, sha256: str) -> None: ...   # lanza ModelNotConfirmed

class AuditSink(Protocol):             # JSONL con cadena de hashes ahora; audit_log después
    def emit(self, action: str, entity: str, entity_id: str, actor: str, payload: dict) -> None: ...

class TrainRunner(Protocol):
    def train(self, plan: "TrainPlan") -> "RunnerResult": ...   # MockRunner | RunPodRunner

@dataclass(frozen=True)
class DatasetItem:                      # SOLO imágenes aprobadas por un humano en el tramo B
    asset_id: str; image: Path; caption: str; mask: Path; reviewer: str

@dataclass(frozen=True)
class TrainRequest:
    items: Sequence[DatasetItem]; steps: int; backend_id: str
    model_sha256: str                   # sha256 del checkpoint REAL (calculado, no el del log)
    actor: str; tramo: str              # "C1" | "C2"; ledger y topes de MH-219

@dataclass(frozen=True)
class TrainResult:
    lora_path: Path | None; lora_hash: str; dataset_hash: str; steps: int
    cost_usd: float; pod_id: str; mock: bool

def run_training(req: TrainRequest, *, pin: ModelPinGate, ledger: SpendLedger,
                 audit: AuditSink, runner: TrainRunner) -> TrainResult: ...
```

Orden OBLIGATORIO dentro de `run_training` (falla cerrado; test que verifica el orden de llamadas):
1. Validar la solicitud: ≥1 item, todos con `reviewer` y aprobados en B, rutas dentro del directorio
   de dataset del sistema (sin hoja de referencia ni nada de terceros), máscara por imagen.
2. `pin.require_confirmed(req.model_sha256)` — antes de cualquier otra cosa con el checkpoint.
   Unverified, rejected y nunca observado bloquean.
3. `require_allowance(ledger, tramo, hoy_UTC, hard_cap)` (MH-219) — antes de crear ningún pod.
4. Pasar captions por la blocklist/Gate; calcular `dataset_hash = hash_dir(...)` (imágenes, captions y
   máscaras) y el sha256 de cada archivo.
5. `runner.train(plan)`. El `MockRunner` es el defecto: sin GPU, genera un `.safetensors` determinista
   de prueba, `cost_usd=0`, `mock=True`. `RunPodRunner` solo con `--execute` y aprobación del dueño,
   sobre `run_pod_with_cap` (backend `adult_allowed=false`, pod terminado siempre).
6. `lora_hash = hash_file(lora)`; `audit.emit("lora.train", ...)` con `dataset_hash`, `lora_hash`,
   `steps`, `backend_id`, `pod_id`, `cost_usd`, `model_sha256`, `actor`; registrar gasto en el libro.
   Si el emit falla, el resultado no se entrega (el LoRA queda sin usar).
7. El LoRA y el dataset son privados (`never_publishable`); el LoRA no se usa en assets hasta que el
   dueño apruebe las muestras y quede registrado su `lora_hash`.

`training/lora_plan.yaml` declara `mask_path`, `source: pending/ aprobado en B` y
`in_training: false` para la hoja de referencia. Sin face swap, sin descargar LoRAs ni imágenes de
terceros. Fase 2 apagada: ningún módulo de este contrato importa `core/chat` ni mensajería.

## Decisión 3 — Contrato de clip I2V de 4 s vertical (`core/comfy` + `core/media`)
Se mantiene `run_i2v` (MH-218) y se añaden tres piezas:

- **Entrada**: solo un asset `approved` del sistema. El worker lo resuelve desde la BD y pasa
  `approved=[input_image]` (mínimo privilegio) y `asset_rating`; rating desconocido del job falla
  cerrado (`-1`) y del asset es `99`. Pasa por el Gate (`sfw`, `apparent_age_min`).
- **Plantilla**: `natural_idle` (4 s, vertical, mismo rostro y ropa), validada contra
  `workflows/motion.yaml`; la marca está en el workflow.
- **Verificación de salida** (`core/media/clip_check.py`, nuevo):
  `verify_clip(path, *, expect_seconds=4.0) -> ClipCheck(watermark_applied, duration_s, width, height, ok)`.
  `ok` exige `has_watermark` (metadato), verificación por fotogramas (≥3 fotogramas muestreados con
  huella de marca o diferencia contra el respaldo), duración 3,5–4,5 s y vertical (alto > ancho).
  `watermark_applied` sale SOLO de esa verificación (nunca de un parámetro ni del workflow). Si no
  es `ok`: se aplica el respaldo `finalize_video` y se reverifica; si sigue sin pasar, se descarta.
- **Registro**: `apps/common/service.register_clip_asset(...)` crea el asset `video` con
  `review_status='pending'`, `parent_asset_id`, prompt/seed/modelo/LoRA/backend y
  `watermark_applied` de `verify_clip`; escribe en `audit_log`. La salida va solo a `pending/`
  (R2 privado). El paso pending→approved lo da un revisor humano en el panel (7.4); no existe otra
  vía ni publicación automática. El clip hereda rating ≥ asset origen.

## Modo mock
`MockRunner` (LoRA), backend mock/ComfyUI mock (I2V) y `AuditSink` en memoria permiten correr todo
el flujo en CI. Los tests con proveedores reales no existen: RunPod solo con aprobación del dueño.

## Reparto
| Agente | Archivos |
|---|---|
| studio-comfy | `core/comfy/lora_train.py`, `core/comfy/train_runner.py` (MockRunner, RunPodRunner), `training/lora_plan.yaml` y `training/lora_persona.yaml` (mask_path), `core/comfy/i2v_flow.py` (rating fail-closed, `approved=[input]`, integración de `verify_clip`), `workflows/motion.yaml` (`natural_idle`), `tests/comfy/test_lora_train.py`, `tests/comfy/test_lora_order.py`, `tests/comfy/test_i2v_verify.py` |
| studio-media | `core/media/loss_mask.py` (`make_loss_mask(size)`, `write_masks(dir)`; solo máscaras), `core/media/clip_check.py` (`verify_clip`), `tests/media/test_loss_mask.py` (determinista, nunca escribe imágenes), `tests/media/test_clip_check.py` |
| studio-backend | `apps/common/model_pin_gate.py` (adaptador BD/JSONL de `ModelPinGate`), `apps/common/audit_sink.py` (JSONL con cadena de hashes + `import-jsonl` que falla si hay truncado), `apps/common/service.py` (`register_clip_asset`, registro del LoRA como `never_publishable`), jobs `lora_train` e `i2v` en el worker, migración aditiva (parent_asset_id, never_publishable), tests con Postgres/Redis temporales |
| studio-compliance | `tests/compliance/test_fase2_apagada.py` (ningún módulo LoRA/I2V importa chat/mensajería), revisión del contenido de pruebas y de cualquier cambio en `core/compliance` |
| studio-arquitectura | este ADR, revisión de cada PR, verificación de la versión fijada de ai-toolkit |

## Pruebas exigidas (cada PR, con mocks)
- `run_training`: con `unverified`/`rejected`/nunca observado no llama a `ledger` ni a `runner`;
  sin revisor o ruta fuera del dataset no hay entrenamiento; el orden de pasos es el definido;
  `lora.train` lleva todos los campos; falla del `audit` ⇒ sin resultado.
- Máscara: determinista, mismo tamaño que la imagen, no escribe imágenes, cubre la banda de la marca.
- I2V: sin asset aprobado ⇒ 0 POST; rating menor ⇒ bloqueo; sin marca verificada ⇒ sin archivo;
  salida solo en `pending/`; duración y vertical comprobadas.
- Fase 2 apagada y sin nodos de face swap (guardia 7.2 existente).

## Consecuencias
- Ninguna opción añade un modo para saltarse la marca, la revisión humana ni la confirmación del
  modelo. El tramo C no arranca sin: este ADR aceptado, condición 1 verificada, ratificación escrita
  del dueño (con nombre) del sha256 del modelo, y los PR anteriores con «QA: APROBADO» y
  «Revisión: OK».
