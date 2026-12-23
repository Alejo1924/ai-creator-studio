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
2. Lanzar un pod barato con el volume montado y descargar el checkpoint (17,2 GB, Comfy-Org/flux1-dev, licencia no comercial de FLUX.1-dev) a `/workspace/models/checkpoints/flux1-dev-fp8.safetensors`. Si pide token de Hugging Face, lo escribe el dueño en el pod, nunca por chat.
3. Apagar ese pod. Los pods siguientes montan el mismo volume y no vuelven a descargar.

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
