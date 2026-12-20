#!/usr/bin/env bash
# Uso: install_nodes.sh <lista> <destino>. Formato de línea: URL@commit
set -euo pipefail
list="$1"; dest="$2"
grep -v -E '^\s*(#|$)' "$list" | while read -r entry; do
  url="${entry%@*}"; ref="${entry##*@}"
  [ "$url" = "$ref" ] && { echo "Falta @commit en: $entry" >&2; exit 1; }
  name="$(basename "$url" .git)"
  git clone "$url" "$dest/$name"
  git -C "$dest/$name" checkout "$ref"
  if [ -f "$dest/$name/requirements.txt" ]; then pip install -r "$dest/$name/requirements.txt"; fi
done
true
