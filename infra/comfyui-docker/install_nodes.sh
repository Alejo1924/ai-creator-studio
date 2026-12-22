#!/usr/bin/env bash
# Uso: install_nodes.sh <lista> <destino>. Formato de línea: URL@commit
# Una lista vacía o solo de comentarios es válida (no hay nodos externos): sale 0.
set -euo pipefail
list="$1"; dest="$2"

# grep sale 1 si no hay líneas (lista solo de comentarios): bajo `set -e`/pipefail mataría el script.
entries="$(grep -v -E '^\s*(#|$)' "$list" || true)"
[ -z "$entries" ] && { echo "install_nodes: sin nodos externos que instalar"; exit 0; }

# Here-string (sin subshell) para que `exit 1` termine de verdad el script.
while read -r entry; do
  url="${entry%@*}"; ref="${entry##*@}"
  [ "$url" = "$ref" ] && { echo "Falta @commit en: $entry" >&2; exit 1; }
  name="$(basename "$url" .git)"
  git clone "$url" "$dest/$name"
  git -C "$dest/$name" checkout "$ref"
  if [ -f "$dest/$name/requirements.txt" ]; then pip install -r "$dest/$name/requirements.txt"; fi
done <<< "$entries"
