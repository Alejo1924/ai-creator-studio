#!/usr/bin/env bash
set -euo pipefail
cd "${COMFYUI_DIR}"
exec python main.py --listen 0.0.0.0 --port 8188
