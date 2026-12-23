#!/usr/bin/env bash
# Arranque de ComfyUI en RunPod. Todo (diagnóstico y ComfyUI) va a stdout Y a un archivo de log.
set -uo pipefail

PORT="${PORT:-8188}"
LOG_DIR="${LOG_DIR:-/workspace/logs}"
mkdir -p "$LOG_DIR" 2>/dev/null || { LOG_DIR=/tmp/logs; mkdir -p "$LOG_DIR"; }
LOG_FILE="$LOG_DIR/comfyui.log"
exec > >(tee -a "$LOG_FILE") 2>&1

echo "=== acs-comfyui start $(date -u +%FT%TZ) | log: $LOG_FILE | puerto: $PORT ==="
cd "${COMFYUI_DIR}" || { echo "FATAL: no existe ${COMFYUI_DIR}"; exit 1; }
echo "ComfyUI ref: $(git describe --tags --always 2>/dev/null)"
command -v nvidia-smi >/dev/null && nvidia-smi --query-gpu=name,memory.total --format=csv,noheader || echo "WARN: sin nvidia-smi"
df -h / /workspace /runpod-volume 2>/dev/null | sed 's/^/disco: /'

# Sección 7.2 (defensa en profundidad): abortar si algún nodo coincide con la lista negra por patrón
# (no es una lista blanca: un nodo desconocido que no coincida NO se veta aquí; eso lo cubre
# custom_nodes.txt con commits fijos y la guardia de CI).
pattern='reactor|face[-_]?swap|roop|insightface|instantid|pulid|ipadapter[-_]?faceid|facefusion|simswap'
nodes=$(ls -1 custom_nodes 2>/dev/null | grep -v -E '^(__pycache__|example_node.*|websocket_image_save.py|.*\.disabled)$' || true)
echo "custom_nodes: ${nodes:-<ninguno>}"
if echo "$nodes" | grep -i -E "$pattern"; then
  echo "FATAL: nodo prohibido (sección 7.2). Abortando."; exit 1
fi
# Sección 7.3: sin el nodo de watermark no se sirve ComfyUI.
if [ ! -f custom_nodes/ai_generated_watermark/__init__.py ]; then
  echo "FATAL: falta el nodo ai_generated_watermark (sección 7.3). Abortando."; exit 1
fi

# Raíz de modelos: MODELS_ROOT, o el network volume (pods: /workspace/models; serverless: /runpod-volume/models).
ROOT="${MODELS_ROOT:-}"
if [ -z "$ROOT" ]; then
  for c in /workspace/models /runpod-volume/models; do [ -d "$c" ] && ROOT="$c" && break; done
fi
if [ -n "$ROOT" ]; then
  echo "Raíz de modelos: $ROOT"
  cat > extra_model_paths.yaml <<EOF
studio:
  base_path: $ROOT
  checkpoints: checkpoints
  diffusion_models: diffusion_models
  text_encoders: text_encoders
  clip_vision: clip_vision
  loras: loras
  vae: vae
  upscale_models: upscale_models
EOF
  ls -1 "$ROOT/checkpoints" 2>/dev/null | sed 's/^/checkpoint: /'
  CKPT="$ROOT/checkpoints/flux1-dev-fp8.safetensors"
  if [ ! -f "$CKPT" ]; then
    echo "WARN: falta checkpoints/flux1-dev-fp8.safetensors (ComfyUI arranca igual, pero image_sfw_v1 fallará)"
  elif [ -n "${FLUX_FP8_SHA256:-}" ]; then
    # Fijación del modelo: el hash esperado lo rellena el dueño (variable del pod, no es secreto).
    # Calcular el sha256 de ~17 GB cuesta tiempo de pod: el resultado se cachea junto al archivo.
    expected="$(echo "$FLUX_FP8_SHA256" | tr 'A-F' 'a-f')"
    size="$(stat -c %s "$CKPT")"
    mtime="$(stat -c %Y "$CKPT")"
    # Clave de caché hash:tamaño:mtime: si el archivo se modifica o sustituye, se vuelve a verificar.
    if [ "$(cat "$CKPT.verified" 2>/dev/null)" = "$expected:$size:$mtime" ]; then
      echo "Modelo verificado antes (cache): sha256 coincide"
    else
      [ -f "$CKPT.verified" ] && echo "AVISO: el modelo cambió (tamaño o mtime) respecto a la última verificación: se recalcula el sha256"
      echo "Verificando sha256 de flux1-dev-fp8.safetensors (puede tardar unos minutos)..."
      actual="$(sha256sum "$CKPT" | cut -d' ' -f1)"
      if [ "$actual" != "$expected" ]; then
        echo "FATAL: sha256 del modelo NO coincide (esperado $expected, real $actual). Abortando."; exit 1
      fi
      echo "$expected:$size:$mtime" > "$CKPT.verified" 2>/dev/null || true
      echo "Modelo verificado: sha256 coincide"
    fi
  elif [ "${FLUX_FP8_TOFU:-}" = "1" ]; then
    # Modo «confianza en el primer uso» (TOFU), explícito. Solo OBSERVA el hash: nunca crea .verified.
    # El estado queda NO VERIFICADO hasta que el dueño lo confirme (docs/imagen-comfyui.md) y rellene
    # FLUX_FP8_SHA256. Mientras tanto el checkpoint no se usa para dataset, entrenamiento ni assets reales.
    size="$(stat -c %s "$CKPT")"
    mtime="$(stat -c %Y "$CKPT")"
    TOFU="$CKPT.tofu"
    seen="$(sed -n 's/.*"sha256":"\([0-9a-f]\{64\}\)".*"size":\([0-9]*\).*"mtime":\([0-9]*\).*/\1:\2:\3/p' "$TOFU" 2>/dev/null)"
    if [ -n "$seen" ] && [ "${seen#*:}" = "$size:$mtime" ]; then
      observed="${seen%%:*}"
    else
      if [ -n "$seen" ]; then
        echo "AVISO: el tamaño o el mtime del modelo cambió desde la observación anterior (hash previo ${seen%%:*}): se recalcula y se SOBRESCRIBE el .tofu; el estado vuelve a NO VERIFICADO y hay que reconfirmar"
      fi
      echo "TOFU: calculando sha256 una vez (puede tardar unos minutos)..."
      observed="$(sha256sum "$CKPT" | cut -d' ' -f1)"
      printf '{"file":"flux1-dev-fp8.safetensors","sha256":"%s","size":%s,"mtime":%s,"status":"unverified"}\n' \
        "$observed" "$size" "$mtime" > "$TOFU" 2>/dev/null || echo "WARN: no se pudo escribir $TOFU"
    fi
    echo "TOFU: sha256 observado=$observed estado=NO VERIFICADO (no usar para dataset, entrenamiento ni assets reales hasta que el dueño lo confirme)"
  else
    echo "WARN: FLUX_FP8_SHA256 vacío: el modelo NO se verifica por sha256"
  fi
else
  echo "WARN: no hay network volume montado ni MODELS_ROOT; ComfyUI arranca sin modelos"
fi

echo "Lanzando ComfyUI en 0.0.0.0:$PORT ..."
PY="$(command -v python || command -v python3)" || { echo "FATAL: no hay python en la imagen"; exit 1; }
exec "$PY" main.py --listen 0.0.0.0 --port "$PORT"
