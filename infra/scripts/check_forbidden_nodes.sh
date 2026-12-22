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
  # Se ignoran los comentarios y SOLO la línea `pattern=` (la lista negra de start.sh, que debe
  # nombrar esos nodos para vetarlos). Cualquier otra línea de start.sh, p. ej. un clone, falla.
  if sed -E '/^[[:space:]]*pattern=/d; s/^[[:space:]]*#.*$//' "$f" | grep -n -i -E "$pattern" >/tmp/.cfn_hit.$$ 2>/dev/null; then
    echo "ERROR: referencia prohibida (sección 7.2) en $f:" >&2
    cat /tmp/.cfn_hit.$$ >&2
    found=1
  fi
done < <(find "$root" -type f \( \
              -path "$root/infra/comfyui-docker/*" -o -path "$root/infra/docker/*" \
              -o -path "$root/workflows/*" -o -path "$root/requirements*.txt" \) \
              -print0)
rm -f /tmp/.cfn_hit.$$

if [ "$found" -ne 0 ]; then exit 1; fi
echo "OK: sin nodos de face swap."
