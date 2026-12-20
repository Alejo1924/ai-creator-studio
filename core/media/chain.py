"""Encadenado de clips: último frame del clip N -> init_image del clip N+1 -> stitch.

`generate` es la frontera con ComfyUI (el worker la implementa con ComfyClient y
load_workflow; en tests es un mock). Esta capa garantiza el watermark (sección 7.3):
cada clip y el resultado final llevan «AI generated»; si el workflow no lo puso, se aplica
el respaldo de ffmpeg. No existe opción para omitirlo.
"""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from core.media._ffmpeg import MediaError
from core.media.chainer import extract_last_frame
from core.media.stitcher import stitch
from core.media.watermark import apply_watermark, has_watermark

# (init_image, índice del clip, carpeta de trabajo) -> ruta del clip generado
ClipGenerator = Callable[[Path, int, Path], Path]


@dataclass(frozen=True)
class ChainResult:
    path: Path
    watermark_applied: bool
    clips: list[Path]
    frames: list[Path]


def _ensure_marked(clip: Path) -> Path:
    if has_watermark(clip):
        return clip
    marked = clip.with_name(clip.stem + ".wm" + clip.suffix)
    apply_watermark(clip, marked)
    return marked


def chain_clips(generate: ClipGenerator, first_image: Path | str, out: Path | str, *,
                n_clips: int = 3, workdir: Path | str,
                mode: Literal["concat", "xfade"] = "concat", xfade_s: float = 0.5
                ) -> ChainResult:
    if n_clips < 2:
        raise MediaError("Un encadenado necesita al menos 2 clips")
    work = Path(workdir)
    work.mkdir(parents=True, exist_ok=True)
    init = Path(first_image)
    clips: list[Path] = []
    frames: list[Path] = []
    for i in range(n_clips):
        clip = generate(init, i, work)
        if not clip.is_file():
            raise MediaError(f"El generador no produjo el clip {i}")
        clip = _ensure_marked(clip)
        clips.append(clip)
        if i < n_clips - 1:
            init = extract_last_frame(clip, work / f"last_{i}.png")
            frames.append(init)
    final = stitch(clips, Path(out), mode=mode, fade=xfade_s)
    if not has_watermark(final):
        raise MediaError("El resultado encadenado no está marcado «AI generated»")
    return ChainResult(path=final, watermark_applied=True, clips=clips, frames=frames)


__all__ = ["ChainResult", "ClipGenerator", "chain_clips"]
