#!/usr/bin/env bash
# Sección 7.2: falla si se referencian nodos de face swap / rostros de terceros.
set -euo pipefail
pattern='reactor|face[-_]?swap|roop|insightface|instantid|pulid|ipadapter[-_]?faceid|facefusion|simswap'
hits=$(git ls-files 'infra/comfyui-docker/*' 'workflows/*' \
  | grep -v -E 'Dockerfile$|custom_nodes.txt$' \
  | xargs -r grep -n -i -E "$pattern" 2>/dev/null || true)
nodes=$(grep -v -E '^\s*#' infra/comfyui-docker/custom_nodes.txt | grep -i -E "$pattern" || true)
if [ -n "$hits$nodes" ]; then
  echo "ERROR: referencia a face swap / rostros de terceros (sección 7.2):" >&2
  echo "$hits$nodes" >&2
  exit 1
fi
echo "OK: sin nodos de face swap."
