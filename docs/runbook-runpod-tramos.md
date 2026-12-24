# Runbook por tramos: dataset → revisión → LoRA → clip I2V (MH-219 / MH-208)

Para Coulson. **Nada se ejecuta sin la confirmación de studio-mentor y la aprobación escrita del
dueño en cada tramo.** Este documento complementa `runbook-runpod-paso1.md` (prueba de conexión).

## Reglas que no cambian (sección 7)
- **Fase 2 APAGADA** (mensajería con fans): no se usa en ningún tramo.
- RunPod se registra **siempre con `adult_allowed=false`**; todo es SFW; sin face swap ni rostros
  de terceros (solo el LoRA propio, entrenado con imágenes del propio sistema).
- La marca «AI generated» es obligatoria dentro del workflow y **se verifica** (`has_stamp` /
  píxeles) antes de que un asset pase a revisión humana; sin `watermark_applied=true` no hay
  `approved`.
- Las candidatas quedan en `pending/` (privado, bucket R2 privado). Nada llega a `approved/` ni se
  publica sin la acción explícita de un revisor en el panel.
- Trazabilidad en `audit_log` (prompt, seed, modelo, LoRA, backend, revisor). Solo inserción.

## Topes (de menor a mayor alcance)
| Tope | Valor | Dónde vive |
|---|---|---|
| Paso 1 sin libro (`MAX_CAP_USD`) | 1,50 (defecto 0,50) | `core/backends/runpod_lifecycle.py` |
| Por job (`RUNPOD_MAX_COST_PER_JOB_USD`) | 3 USD | adaptadores; solo el dueño lo cambia |
| Por día (`RUNPOD_MAX_COST_PER_DAY_USD`) | 5 USD | worker; solo el dueño lo cambia |
| Total del plan | 15 USD | `core/backends/ledger.py` (no sube de 15) |
| Por tramo | paso1 0,5 · A 2,0 · C1 2,5 · C2 2,5 · D 1,0 | `TRAMO_CAPS` |

`run_pod_with_cap(api, ..., hard_cap_usd=x, ledger=SpendLedger(ledger_path()), tramo="A")`:
- **Sin `ledger`** rige el tope de main (`MAX_CAP_USD`); pasar `tramo` sin `ledger` es un error.
- **Con `ledger` + `tramo`** el tope pedido debe caber en `allowance` (mínimo de: cap del tramo −
  gastado, 15 − total, 5 − hoy, 3 por job). Si no hay margen, o el libro falta/está vacío en un
  tramo posterior a A, lanza `LedgerError` **antes de crear el pod**.
- **El pod se termina al acabar CADA tramo** (éxito, error o tope; `finally` + comprobación), no
  solo cuando se llega al tope. Aun así, revisar la consola (pods **y volúmenes**).
- El libro está en una ruta **absoluta**: `RUNPOD_SPEND_LEDGER` (por defecto `runpod_spend.jsonl`
  en la raíz del repo); una ruta relativa se rechaza. No se leen archivos de variables.

```powershell
python -m core.backends.ledger status
python -m core.backends.ledger allowance A   # sale con código != 0 si no hay margen
# ... tramo ... luego, con el gasto REAL de la consola:
python -m core.backends.ledger record A 1.62 `
  --pod <pod_id>
```

## Reparto sin subir topes
- **Día 1:** Paso 1 (≤0,5) + tramo A (≤2,0); luego tramo B (revisión, pod apagado).
- **Día 2:** C1 (pasos 0-1000, cap 2,5). **Día 3:** C2 (1000-2000) y, si queda margen, D (≤1,0).
- Entrenar 2000 pasos de una vez (≈3,1-3,6 USD [E]) supera el tope por job (3): por eso C1/C2.
- Los tramos A y C necesitan un network volume (≈0,07-0,09 USD/GB·mes); no lo cubre el tope del
  pod: sumarlo a mano al libro y borrarlo al terminar (bajar antes el `.safetensors`).

## Tramo A — dataset en el sistema (cap 2,0) · modo estricto sha256
- Imagen `acs-comfyui` (`infra/comfyui-docker`, sin modelos) + network volume con
  `flux1-dev-fp8.safetensors` (licencia no comercial: el dueño la revisa).
- **Modo estricto, sin TOFU:** `FLUX_FP8_SHA256` definido en el servidor (lo carga el dueño) y el
  log de arranque debe decir **«Modelo verificado»**. Con `FLUX_FP8_TOFU=1` el checkpoint queda
  `unverified` y **no se usa** en A ni en B: el tramo no arranca.
- Workflow: **`image_sfw_step1_v2`** (FluxGuidance + `AIGeneratedWatermark` obligatorio) y el
  **step1 multivariante** (`python -m core.backends.step1 --variants N`, máx. `MAX_VARIANTS`),
  que genera variantes de prompt por el Compliance Gate y guarda `variants.json`.
- Texto del personaje: fuente única `core/prompts/ariana_images.yaml`.
- Antes de pasar cada candidata a revisión se **verifica la marca** (`has_stamp`/píxeles); las que
  fallan se descartan o pasan por el respaldo ffmpeg. Quedan en `pending/` privadas.
- Al terminar: bajar candidatas, terminar el pod, registrar el gasto real, comentar en MH-219.

## Tramo B — revisión humana del dueño (sin GPU)
- Imagen por imagen en el panel: conservar 20-30 coherentes, descartar cualquier imagen que
  aparente < 25 años o se parezca a una persona real. Cada decisión queda en `audit_log`.
- Las imágenes de entrenamiento llevan marca y no se publican. Anotar
  `hash_dir(<dataset>)` (`core.comfy.hashing`, SHA-256).

## Tramo C — entrenamiento LoRA (C1 y C2) · bloqueado hasta MH-310 y MH-318
- **No arranca** hasta que **MH-310 y MH-318** estén cableados y fusionados (confirmarlo en el
  tablero); sin eso, el LoRA no tiene la trazabilidad ni la verificación exigidas.
- Al terminar: `hash_file(<lora>.safetensors)` y evento `lora.train` en `audit_log` con el helper
  existente (`dataset_hash`, `lora_hash`, `steps`, `backend`, `pod_id`, `cost_usd`).
- Tras C, `image_sfw_v1` (con `LoraLoader`) ya puede usarse; antes, solo los workflows sin LoRA.

## Tramo D — clip I2V (cap 1,0)
- Solo desde un asset `approved` del sistema (`run_i2v`); sale a `pending/` con marca y pasa por
  revisión humana. El grueso del costo es descargar los modelos Wan al volume.

## Reporte de gasto real por tramo (comentario en la tarjeta)
tramo/pod_id/volume · `estimated_usd` del informe · gasto real (`provider_billing` **y** consola;
si difieren manda la consola) · volume (USD/h × horas) · salida de `ledger status` · topes
(≤3 job, ≤5 día, ≤15 total) · pod terminado y consola revisada. Registrar SIEMPRE el gasto
real, nunca la clave.

Si algo apunta a pasar de 15 USD: parar, no reintentar, avisar al dueño.
