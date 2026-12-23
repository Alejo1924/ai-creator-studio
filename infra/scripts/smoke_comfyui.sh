#!/usr/bin/env bash
# Prueba de humo de la imagen de ComfyUI en un runner SIN GPU.
# Uso: smoke_comfyui.sh <imagen>
# ComfyUI carga todos los nodos (incluido el de watermark, 7.3) en CPU y sale. El paquete
# `triton` falso (solo CI, montado en solo lectura) evita el crash «0 active drivers» de
# comfy_kitchen; la imagen en sí NO lo contiene, así que en RunPod con GPU triton funciona normal.
set -euo pipefail
img="${1:?uso: smoke_comfyui.sh <imagen>}"
stubs="$(cd "$(dirname "$0")/../comfyui-docker/ci_stubs" && pwd)"

docker run --rm \
  -e PYTHONPATH=/ci_stubs \
  -v "$stubs:/ci_stubs:ro" \
  "$img" python main.py --cpu --quick-test-for-ci
