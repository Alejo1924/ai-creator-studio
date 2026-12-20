"""Utilidades comunes para invocar ffmpeg/ffprobe."""
from __future__ import annotations

import shutil
import subprocess
from pathlib import Path


class MediaError(RuntimeError):
    """Fallo al procesar medios con ffmpeg."""


def require_binary(name: str) -> str:
    path = shutil.which(name)
    if path is None:
        raise MediaError(f"No se encontró el binario '{name}' en PATH")
    return path


def run(cmd: list[str]) -> str:
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
    except OSError as exc:
        raise MediaError(f"No se pudo ejecutar {cmd[0]}: {exc}") from exc
    if proc.returncode != 0:
        raise MediaError(f"{cmd[0]} falló ({proc.returncode}): {proc.stderr.strip()[-500:]}")
    return proc.stdout


def probe_duration(path: Path) -> float:
    out = run([
        require_binary("ffprobe"), "-v", "error", "-show_entries", "format=duration",
        "-of", "default=nw=1:nk=1", str(path),
    ])
    try:
        return float(out.strip())
    except ValueError as exc:
        raise MediaError(f"Duración ilegible para {path}") from exc


def ensure_input(path: Path) -> None:
    if not path.is_file():
        raise MediaError(f"No existe el archivo de entrada: {path}")
