#!/usr/bin/env bash
# Sección 7.2: falla si se referencian nodos de face swap / rostros de terceros.
# Uso: check_forbidden_nodes.sh [raíz-del-repo]   (por defecto, el directorio actual)
# Escanea infra/comfyui-docker (Dockerfile, install_nodes.sh, custom_nodes.txt, ...),
# infra/docker, workflows/ y requirements*.txt, ignorando las líneas de comentario.
set -euo pipefail
root="${1:-.}"
pattern='reactor|face[-_]?swap|roop|insightface|instantid|pulid|ipadapter[-_]?faceid|facefusion|simswap'

found=0
while IFS= read -r -d '' f; do
  if sed -E 's/^[[:space:]]*#.*$//' "$f" | grep -n -i -E "$pattern" >/tmp/.cfn_hit.$$ 2>/dev/null; then
    echo "ERROR: referencia prohibida (sección 7.2) en $f:" >&2
    cat /tmp/.cfn_hit.$$ >&2
    found=1
  fi
done < <(find "$root" -type f \( \
              -path "$root/infra/comfyui-docker/*" -o -path "$root/infra/docker/*" \
              -o -path "$root/workflows/*" -o -path "$root/requirements*.txt" \) \
              ! -path "$root/infra/comfyui-docker/start.sh" -print0)
# start.sh se excluye porque contiene la lista negra (el patrón) para abortar en el arranque;
# tests/infra/test_comfyui_image_files.py comprueba que sigue bloqueando esos nodos.
rm -f /tmp/.cfn_hit.$$

if [ "$found" -ne 0 ]; then exit 1; fi
echo "OK: sin nodos de face swap."
