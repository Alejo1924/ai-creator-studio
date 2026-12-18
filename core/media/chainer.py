"""Clip Chainer: último frame de un clip como imagen de entrada del siguiente."""
from __future__ import annotations

from pathlib import Path

from core.media._ffmpeg import MediaError, ensure_input, require_binary, run


def build_last_frame_cmd(ffmpeg: str, clip: Path, out: Path) -> list[str]:
    # -sseof busca desde el final; -update 1 sobrescribe hasta quedarse con el último frame.
    return [ffmpeg, "-y", "-v", "error", "-sseof", "-1", "-i", str(clip),
            "-update", "1", "-q:v", "1", str(out)]


def extract_last_frame(clip: Path | str, out: Path | str) -> Path:
    clip, out = Path(clip), Path(out)
    ensure_input(clip)
    out.parent.mkdir(parents=True, exist_ok=True)
    run(build_last_frame_cmd(require_binary("ffmpeg"), clip, out))
    if not out.is_file() or out.stat().st_size == 0:
        raise MediaError(f"No se generó el último frame de {clip}")
    return out
