# Runbook por tramos: dataset → revisión → LoRA → clip I2V (MH-219 / MH-208)

Para Coulson. **Nada se ejecuta sin la confirmación de studio-mentor y la aprobación escrita del
dueño en cada tramo.** Tope total **15 USD** (el dueño aprobó ≈ 8 USD de plan). RunPod siempre
`adult_allowed=false`; todo SFW; Ariana con su descriptor fijo (MH-208) y sin face swap.

## Estado del Paso 1 (prueba de conexión)
No hay en el tablero ningún informe de ejecución del Paso 1 (ni gasto real). Tratarlo como **no
ejecutado** hasta que Coulson comente el JSON de `step1` con `provider_billing` y lo contraste con
la consola. Su gasto entra al libro (`paso1`).

## Topes y su efecto (importante: léelo antes de aprobar)
| Tope | Valor | Dónde vive | Quién lo sube |
|---|---|---|---|
| Por job (`RUNPOD_MAX_COST_PER_JOB_USD`) | 3 USD | adaptadores/factory de `core/backends` | solo el dueño, en su archivo de variables |
| Por día (`RUNPOD_MAX_COST_PER_DAY_USD`) | 5 USD | worker (studio-backend) sobre `jobs.cost_usd` | solo el dueño, en su archivo de variables |
| Total del plan | 15 USD | `core/backends/ledger.py` (no sube de 15) | nadie en código |
| Por tramo | paso1 0,5 · A 2,0 · C1 2,5 · C2 2,5 · D 1,0 (=8,5) | `TRAMO_CAPS` | revisión de arquitectura |

**Aviso:** entrenar 2000 pasos de una vez cuesta ≈ 3,1-3,6 USD [E] (0,89 × 3,5-4 h): **supera el
tope por job (3)** y, sumado a lo demás del mismo día, **el diario (5)**. El entrenamiento corre
directo en el pod (no es un job del worker), pero se respetan ambos topes como política y el libro
los aplica. **No se tocan ni se leen las variables.** Reparto sin subirlos:
- **Día 1:** Paso 1 (≤0,5) + tramo A (≤2,0) = ≈ 2,5 máx. Luego **tramo B** (revisión, pod apagado).
- **Día 2:** C1 = pasos 0-1000 (≈ 1,5-2,0 [E]). Cap 2,5 → cabe en job (3) y día (5).
- **Día 3:** C2 = pasos 1000-2000 reanudando (≈ 1,3-1,9 [E]) y, si queda margen, D (≤1,0).
  Día 3 ≤ 3,5 máx. Total de los tramos ≈ 8,5 máx.; **reserva de reintentos ≈ 6,5** dentro de 15.
- Si ai-toolkit **no reanuda** desde el checkpoint [no verificado: probar con `save_every: 250`],
  la alternativa sin subir topes es entrenar 1500 pasos (≈ 2,3-2,7 [E]) en una sola sesión; si el
  dueño prefiere los 2000 de una vez, debe subir él `RUNPOD_MAX_COST_PER_JOB_USD` a ≥ 4.
- **Los tramos A y C necesitan un network volume** (si no, al terminar el pod se pierden dataset y
  checkpoints entre días): 30-50 GB ≈ 0,09 USD/GB/mes [V] cobrado por hora (≈ 0,4-0,5 USD por
  3-4 días [E]) **aunque no haya pods**. No lo cubre el tope del pod: súmalo a mano al libro
  y **bórralo al terminar** (se pierden modelos y LoRA: bajar antes el `.safetensors`).

## Libro de gasto (cada tramo, antes y después)
```powershell
python -m core.backends.ledger status
python -m core.backends.ledger allowance A
# ... tramo ... luego, con el gasto real de la consola/proveedor:
python -m core.backends.ledger record A 1.62 `
  --pod <pod_id>
```
- `allowance` = mínimo de: cap del tramo − lo gastado, 15 − total, 5 − hoy, 3 por job. Si es **0, el
  tramo no arranca**. Ese valor es el `hard_cap_usd` del pod (`run_pod_with_cap(..., hard_cap_usd=x,
  ceiling_usd=x, ledger=SpendLedger(ledger_path()), tramo="A")`). Sin `ceiling_usd` el tope sigue
  en 0,50; con `ceiling_usd` > 0,50 el código exige `ledger` y `tramo` y lanza `LedgerError` si el
  margen es ≤ 0 o `hard_cap_usd` lo excede (antes de crear el pod).
- El libro vive en una ruta **absoluta**: variable `RUNPOD_SPEND_LEDGER` (por defecto
  `runpod_spend.jsonl` en la raíz del repo, sin depender del directorio actual). Un tramo posterior
  a A falla si el libro falta o está vacío. El CLI `allowance` sale con código ≠ 0 si el margen es ≤ 0.
- `run_pod_with_cap` detiene y **termina el pod** al alcanzar el tope (estimado = USD/h × tiempo,
  con 1,34 USD/h conservador hasta que RunPod informe el costo). Contrastar siempre con la consola.

## Tramo A — dataset en el sistema (cap 2,0; ≈ 0,9-1,5 [E], 1-1,5 h)
- **Imagen y modelo (decisión: opción a):** imagen base `infra/comfyui-docker` SIN modelos (no hay
  imagen con FLUX publicada) + network volume con **`flux1-dev-fp8.safetensors`** en
  `/runpod-volume/models/checkpoints` [V, huggingface.co/Comfy-Org/flux1-dev, 2026-12-22: no es
  gated; licencia «flux-1-dev-non-commercial»: el dueño debe revisar sus términos antes de usar las
  imágenes comercialmente]. Es un checkpoint todo-en-uno (con CLIP y VAE): el `flux1-dev.safetensors`
  oficial de BFL (gated) solo trae el modelo de difusión y **no carga con `CheckpointLoaderSimple`**
  (haría falta ampliar `ALLOWED_CLASSES`, que requiere revisión de compliance). El volume es el que
  A y C ya necesitan: no se hornea nada en la imagen. Antes de A, comprobar que el modelo está.
- **Workflow sin LoRA:** `image_sfw_step1_v1` (checkpoint fp8, 768×1344 vertical, marca «AI
  generated»). `image_sfw_v1` (con `LoraLoader`) solo vale tras el tramo C.
- Pod 4090 con ComfyUI + FLUX.1-dev (`image_sfw_step1_v1`, con marca «AI generated»). Tarifa 0,89 USD/h
  [V, runpod.io/pricing 2026-12-20], facturación por segundo [V, docs.runpod.io/pods/pricing].
- **Realismo fotográfico (opción A del dueño: como las referencias, no foto animada ni estilo IA).**
  Fuente ÚNICA de texto: `core/prompts/ariana_images.yaml` (`descriptor` + `style` + `negative`);
  `core.backends.step1` y las plantillas lo leen de ahí, no se copia a mano. El estilo pide: foto
  vertical de celular 9:16, luz natural de ventana, momento espontáneo, poros y textura de piel
  visibles, imperfecciones sutiles, algo de grano y poca profundidad de campo. Negativos: cartoon,
  anime, ilustración, 3D/CGI, piel plástica/cerosa/retocada, look doll, filtro de belleza, HDR,
  luz de estudio/ring light, manos/dedos mal, texto. Con CFG 3,5 en el KSampler el negativo SÍ actúa
  en este workflow. Si salen caras «lisas», subir pasos a 30-35 antes que cambiar el descriptor.
- 60-100 candidatas por **jobs del sistema** (prompt de `core/prompts`/descriptor fijo → Compliance
  Gate → `audit_log` con prompt, seed, modelo y backend). Nada fuera del sistema: la hoja de
  referencia (gpt-image) es solo especificación visual y no entra al dataset ni a ningún workflow.
- Estimación de ~10-20 s/imagen y setup 0,5-1 h es **[E, sin medir]**; sin LoRA la coherencia de
  rostro depende del descriptor: puede hacer falta sobregenerar (≤ 100).
- Al terminar: bajar candidatas, **terminar el pod**, registrar gasto, comentar en MH-219.

## Tramo B — revisión humana del dueño (sin GPU, pod apagado)
- El dueño revisa **imagen por imagen** en el panel: conserva 20-30 coherentes (mismo lunar, pelo,
  ojos), descarta cualquier imagen que aparente < 25 años, se parezca a una persona real o no
  coincida con el descriptor. Cada decisión queda con revisor en `audit_log`.
- Las imágenes aprobadas para entrenamiento **llevan marca** y no pasan a `approved/` ni se
  publican (`never_publishable`). Captions: `pers0na_ai, <descriptor fijo>, <plano, luz, ropa>`,
  todas por `find_violations`.
- Calcular y anotar `hash_dir(<carpeta del dataset>)` (`core.comfy.hashing`, SHA-256).

## Tramo C — entrenamiento LoRA con ai-toolkit (C1 y C2, cap 2,5 c/u)
- Config `training/lora_persona.yaml` (trigger `pers0na_ai`, Flux.1-dev, 2000 pasos, `save_every: 250`).
  Dataset en `/workspace/dataset/persona_v1` (el del tramo B). Comando dentro del pod:
```powershell
python run.py `
  /workspace/config/lora_persona.yaml
```
- Vigilar el tiempo: si el estimado del libro llega al `allowance`, el pod se termina; se conserva
  el último checkpoint (bajarlo antes). Al acabar: `hash_file(<lora>.safetensors)`.
- **audit_log (7.7):** al terminar C2 (o la sesión única) se inserta con el helper existente de
  studio-backend, sin endpoint ni migración (solo inserción por trigger):
  `apps.common.db.audit(conn, "lora_training", <pod_id o id de entrenamiento>, "lora.train", <actor>, payload)`
  con `payload = {dataset_hash, lora_hash, steps, backend, pod_id, cost_usd}` (SHA-256 de
  `core/comfy/hashing.py`). Lo ejecuta quien tenga acceso a la BD (Coulson, desde el servidor);
  si se prefiere un endpoint POST interno, pedirlo a studio-backend en la tarjeta.
- **Costo de pods fuera del worker:** queda en el libro `core/backends/ledger.py` más el evento
  de audit_log anterior (trazado e inmutable). No hay tabla propia (sería una migración aditiva
  que solo crea backend si arquitectura la pide). Los topes 3/job y 5/día no se tocan.
- Criterio de aceptación: muestras coherentes aprobadas por el dueño.

## Tramo D — clip I2V de 3-5 s desde un asset aprobado (cap 1,0)
- Solo desde un asset `approved` del sistema (`run_i2v`: regex + approved_inputs; sale a `pending/`
  con marca, revisión humana antes de aprobar). Plantillas de `workflows/motion.yaml`.
- **Clip realista:** plantilla `natural_idle` (4 s = 65 frames a 16 fps, vertical): giro e
  inclinación leves de cabeza, parpadeo suave, respiración con movimiento sutil de hombros, media
  sonrisa, pelo casi quieto, luz natural y mismo rostro y ropa. Sin baile ni movimientos amplios
  (deforman la cara). Criterio: el dueño ve el clip en el panel; rostro estable y sin parpadeo
  de luz o «temblor» de textura de piel.
- ≈ 0,07-0,18 por clip [E]; el grueso es descargar los modelos Wan (decenas de GB [E]): con el
  volumen ya montado baja el costo. Si no hay modelos Wan en el volumen, el cap de 1,0 puede
  no alcanzar: pedir otro día/otra aprobación.

## Reporte de gasto real por tramo (obligatorio, en el comentario de la tarjeta del tramo)
Al cerrar cada tramo (MH-294 Paso 1, MH-295 A, MH-296 C/D), un comentario con esta tabla:

| Campo | Contenido |
|---|---|
| tramo / pod_id / volume | `paso1`, `A`, `C1`, `C2`, `D` y los ids |
| estimado del código | `estimated_usd` del informe de `run_pod_with_cap` |
| gasto real | `provider_billing` de la API **y** la cifra de la consola de RunPod (si difieren, manda la consola) |
| volume | USD/h × horas vivo (se suma a mano al libro) |
| libro | salida de `ledger status` tras `record` (total y de hoy) |
| topes | sigue ≤ 3 por job, ≤ 5 el día, ≤ 15 total |
| apagado | pod terminado y volume/pods vistos en la consola |

Registrar SIEMPRE el gasto real (no el estimado) con `ledger record`. Nunca incluir la clave.

## Siempre
- Terminar el pod, comprobar la consola (pods **y volúmenes**), registrar en el libro, comentar
  gasto real vs estimado en MH-219/MH-208.
- Si algo apunta a pasar de 15 USD total: parar, no reintentar, avisar al dueño.
