# Imagen `acs-comfyui` y modelos en network volume

La imagen trae **ComfyUI y sus dependencias ya instalados** (más ffmpeg, curl y el nodo propio de watermark). **No** trae modelos ni nodos de face swap (sección 7.2). Si el nodo de watermark falta, el build falla y el arranque aborta (7.3).

## Qué falló antes

Los dos intentos del Paso 1 usaron una imagen **sin** ComfyUI y lo instalaban al arrancar (clone + pip + 17 GB): ComfyUI no estaba listo cuando el proxy de RunPod consultó el puerto 8188 (502/404) y no había logs. Esta imagen elimina esa espera.

## Base, torch y CUDA

Base: `runpod/pytorch:2.8.0-py3.11-cuda12.8.1-cudnn-devel-ubuntu22.04`, fijada por tag **y por digest** (`sha256:cb154fcc…`), con torch 2.8.0. Motivo: ComfyUI v0.49.0 (`comfy_kitchen` usa `torch.library.custom_op` con `list[int]`) falla con torch 2.4 en la prueba de humo; exige torch ≥ 2.6. El build comprueba `torch >= 2.6`. No existen variantes `-runtime` de esta familia. La imagen es grande (~10 GB comprimida): `infra/scripts/free_disk.sh` libera disco en el runner antes de construir.

**RTX 4090 y driver:** Ada (sm_89) está soportada por torch 2.8 con CUDA 12.8. CUDA 12.8 exige un driver NVIDIA del host ≥ 570. **No he podido comprobar el driver de los hosts de EU-RO-1**: al crear el pod/endpoint, en RunPod filtra «Allowed CUDA versions» = 12.8 (o superior) para que solo caiga en hosts compatibles; si el log muestra `CUDA driver version is insufficient`, es esto.

## Arranque y logs

`/opt/start.sh` escribe todo a **stdout y a `/workspace/logs/comfyui.log`** (o `/tmp/logs` si no existe `/workspace`): versión de ComfyUI, GPU, discos, nodos personalizados, raíz de modelos y checkpoints visibles. Verás en el log de RunPod `Lanzando ComfyUI en 0.0.0.0:8188`; ComfyUI queda listo cuando imprime su propia línea de servidor. `HEALTHCHECK` consulta `http://127.0.0.1:8188/system_stats`.

## Modelo FLUX.1-dev en un network volume

El modelo **no va dentro de la imagen**. Estructura que espera ComfyUI (la raíz es `/workspace/models` en un Pod y `/runpod-volume/models` en Serverless; `start.sh` la detecta, o se fija con la variable `MODELS_ROOT`):

```
<raíz>/                                        # = /workspace/models (pod) o /runpod-volume/models (serverless)
  checkpoints/flux1-dev-fp8.safetensors      # imagen (image_sfw_v1), ~17,2 GB
  loras/                                     # LoRA propio del personaje
  vae/  clip_vision/  text_encoders/  diffusion_models/   # Wan I2V, cuando se use
```

Pasos (los ejecuta el dueño en la consola de RunPod; coste recurrente del volume: ver MH-294):
1. Storage → New Network Volume, de ≥ 25 GB, **en el mismo datacenter** que el pod.
2. Lanzar un pod barato con el volume montado y descargar el checkpoint (17,2 GB, Comfy-Org/flux1-dev, licencia no comercial de FLUX.1-dev) a `/workspace/models/checkpoints/flux1-dev-fp8.safetensors`, **siempre fijando la revisión (commit) de Hugging Face, nunca `resolve/main`**. El commit lo elige el dueño en la página del repo (pestaña «Files» → «History» → copiar el hash del commit) y lo pasa en `HF_MODEL_REVISION`; no hay valor por defecto y el comando falla si falta. **Terminal del pod (bash, no PowerShell):**
   ```
   : "${HF_MODEL_REVISION:?define HF_MODEL_REVISION con el commit de Hugging Face}"
   curl -L --fail -o /workspace/models/checkpoints/flux1-dev-fp8.safetensors \
     "https://huggingface.co/Comfy-Org/flux1-dev/resolve/${HF_MODEL_REVISION}/flux1-dev-fp8.safetensors"
   ```
   Si pide token de Hugging Face, lo escribe el dueño en el pod, nunca por chat.
3. Apagar ese pod. Los pods siguientes montan el mismo volume y no vuelven a descargar.

### Fijar el modelo por sha256

Para que ningún pod arranque con un archivo distinto del aprobado, el dueño fija el hash. **No se incluye ningún hash en el repo**: lo calcula el dueño una sola vez sobre el archivo que descargó y lo guarda como variable del pod `FLUX_FP8_SHA256` (no es un secreto). En PowerShell, si tiene el archivo en su PC:

```powershell
Get-FileHash `
  -Algorithm SHA256 `
  -Path .\flux1-dev-fp8.safetensors | Select-Object -ExpandProperty Hash
```

Si solo está en el volume, desde un pod con el volume montado (terminal del pod, no PowerShell): `sha256sum /workspace/models/checkpoints/flux1-dev-fp8.safetensors`. Contrasta el resultado con el que publica la página de Hugging Face del archivo (Comfy-Org/flux1-dev → archivo → «SHA256») antes de darlo por bueno.

Al arrancar, `start.sh` compara: si `FLUX_FP8_SHA256` está definida y el hash **no coincide**, aborta (`FATAL: sha256 del modelo NO coincide`) y ComfyUI no se lanza; si coincide, deja un archivo `.verified` junto al modelo (hash + tamaño) para no recalcular en los pods siguientes; si está vacía, avisa `WARN: ... NO se verifica` y arranca. Ojo: calcular el hash de ~17 GB cuesta tiempo de pod la primera vez (unos minutos según el disco).

### Modo «confianza en el primer uso» (TOFU), solo si aún no hay hash

Si el dueño todavía no tiene el hash, puede arrancar con `FLUX_FP8_TOFU=1` y `FLUX_FP8_SHA256` vacía. `start.sh` calcula el sha256 **una vez**, lo escribe en el log (`TOFU: sha256 observado=… estado=NO VERIFICADO`) y en `flux1-dev-fp8.safetensors.tofu` (JSON con hash, tamaño, mtime y `"status":"unverified"`). **Nunca crea `.verified` por esta vía.** Sin `FLUX_FP8_TOFU=1`, avisa como antes. Si `FLUX_FP8_SHA256` está definida, manda la verificación estricta (aborta si no coincide) y TOFU se ignora. La caché `.verified` usa la clave `hash:tamaño:mtime`: si el archivo cambia o se sustituye, se vuelve a verificar.

**Sin confirmación del dueño, ese checkpoint no se usa para dataset, entrenamiento ni assets reales.** Para confirmarlo (en el servidor, con la base de datos configurada; la decisión debe llevar el nombre de una persona):

```powershell
python -m apps.common.model_pin observe /ruta/flux1-dev-fp8.safetensors.tofu `
  --actor <quien-observa>
python -m apps.common.model_pin confirm <sha256> `
  --actor <nombre-del-dueño> `
  --note "coincide con el sha256 publicado en Hugging Face"
```

(`reject` en lugar de `confirm` si no coincide). **Actores:** `observe` queda registrado como `server`; quien confirma o rechaza debe ser una persona (nunca `server` ni `worker`) y **distinta de quien hizo la observación**; el sistema lo rechaza si coincide. Un `observe` posterior sobre el mismo hash vuelve el estado a `unverified` y exige reconfirmar. Todo queda en `audit_log` (solo inserción): `model.hash_observed` con estado `unverified`, y luego `model.hash_confirmed` o `model.hash_rejected`. Confirmar **no** modifica el modelo: después el dueño fija `FLUX_FP8_SHA256` con ese hash para pasar al modo estricto. El código que use el checkpoint para dataset, entrenamiento o assets reales **debe** llamar antes a `apps.common.model_pin.require_model_confirmed(conn, sha256)`, que lanza `ModelNotConfirmed` si el hash no está confirmado. **Estado actual:** esa guarda existe y está probada, pero aún ningún camino de dataset/entrenamiento/assets la llama (esos módulos son de otros agentes: pedido a studio-comfy y studio-backend). Mientras no la llamen, es un **control manual** del dueño, y toda salida generada con un checkpoint no confirmado (incluido el Paso 1) es **solo prueba técnica**: no se aprueba, no se publica y no entra en dataset.

## Descarga de la imagen desde GHCR: público o privado

- **Público (recomendado para el Paso 1):** la imagen no contiene modelos, claves ni datos del personaje (solo ComfyUI, el nodo de watermark y dependencias). RunPod hace `pull` sin credenciales y el código actual de `core/backends` ya funciona tal cual. En GitHub: Packages → `acs-comfyui` → Package settings → Change visibility → Public.
- **Privado:** RunPod sí puede bajar imágenes privadas de GHCR con «Container Registry Auth» (credencial con usuario de GitHub y un token con permiso `read:packages`, que el dueño crea en la consola de RunPod o con su API, nunca por chat). Pero `core/backends/runpod_lifecycle.py` hoy **no envía** ningún campo de credencial al crear el pod (solo `image`), así que habría que añadirlo (el nombre exacto del campo, `containerRegistryAuthId`, hay que verificarlo en el esquema vigente de `POST /pods`) y probarlo.

## Construir y publicar la imagen (lo hace el dueño)

Opción botón: GitHub → Actions → **Publicar imagen ComfyUI (manual)** → Run workflow (tag `1.0.0`, ComfyUI `v0.49.0`). Con `gh` en PowerShell:

```powershell
gh workflow run publish-comfyui.yml `
  --repo Alejo1924/ai-creator-studio `
  -f tag=1.0.0 `
  -f comfyui_ref=v0.49.0
```

Cada publicación sube dos tags: el elegido (p. ej. `1.0.0`) y `sha-<7 primeros del commit>`. Si el push da `error from registry: denied` con todas las capas «Pushed», el paquete `acs-comfyui` ya existía sin acceso de Actions para este repo: GitHub → su perfil → Packages → `acs-comfyui` → Package settings → «Manage Actions access» → Add Repository → `ai-creator-studio` con rol **Write**, y relanzar el workflow.

Después, GitHub → Packages → `acs-comfyui` → Package settings → visibilidad **Public** (la imagen no lleva modelos ni claves). Imagen: `ghcr.io/alejo1924/acs-comfyui:1.0.0`.

## Plantilla del pod

Imagen `ghcr.io/alejo1924/acs-comfyui:1.0.0`; GPU RTX 4090; network volume montado en `/workspace`; puerto HTTP `8188`; sin variables secretas en el pod. Tras arrancar, mirar el log; si el proxy da 502 espera a la línea de servidor de ComfyUI en el log y no recrees el pod.
