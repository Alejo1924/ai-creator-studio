#!/usr/bin/env bash
# Libera disco en un runner de GitHub Actions antes de construir la imagen de ComfyUI
# (la base runpod/pytorch devel se extrae a >10 GB y el runner trae ~14 GB libres).
# Solo borra software preinstalado del runner e imágenes docker locales; nunca el repo.
set -uo pipefail

echo "== disco ANTES =="
df -h /
sudo rm -rf /usr/share/dotnet /usr/local/lib/android /opt/ghc /opt/hostedtoolcache/CodeQL \
  /usr/local/.ghcup /usr/share/swift
docker image prune -af || true
echo "== disco DESPUÉS =="
df -h /
