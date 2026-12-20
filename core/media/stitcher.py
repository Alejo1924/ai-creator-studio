"""Stitcher: une clips con concat o xfade."""
from __future__ import annotations

from pathlib import Path

from core.media._ffmpeg import MediaError, ensure_input, probe_duration, require_binary, run


def build_xfade_filter(durations: list[float], fade: float, transition: str = "fade") -> str:
    """Cadena de filtros xfade para N clips de vídeo (sin audio)."""
    if len(durations) < 2:
        raise MediaError("xfade requiere al menos 2 clips")
    if fade <= 0 or any(d <= fade for d in durations):
        raise MediaError("La transición debe ser > 0 y menor que la duración de cada clip")
    parts: list[str] = []
    prev, acc = "[0:v]", durations[0]
    for i in range(1, len(durations)):
        label = f"[v{i}]"
        parts.append(
            f"{prev}[{i}:v]xfade=transition={transition}:duration={fade}:offset={acc - fade:.3f}"
            f"{label}"
        )
        prev, acc = label, acc + durations[i] - fade
    return ";".join(parts)


def build_concat_filter(n: int) -> str:
    ins = "".join(f"[{i}:v]" for i in range(n))
    return f"{ins}concat=n={n}:v=1:a=0[v]"


def stitch(clips: list[Path | str], out: Path | str, *, mode: str = "concat",
           fade: float = 0.5, transition: str = "fade") -> Path:
    paths = [Path(c) for c in clips]
    out = Path(out)
    if len(paths) < 2:
        raise MediaError("Se necesitan al menos 2 clips")
    if mode not in ("concat", "xfade"):
        raise MediaError(f"Modo desconocido: {mode}")
    for p in paths:
        ensure_input(p)
    if mode == "xfade":
        flt = build_xfade_filter([probe_duration(p) for p in paths], fade, transition)
        label = f"[v{len(paths) - 1}]"
    else:
        flt, label = build_concat_filter(len(paths)), "[v]"
    cmd = [require_binary("ffmpeg"), "-y", "-v", "error"]
    for p in paths:
        cmd += ["-i", str(p)]
    cmd += ["-filter_complex", flt, "-map", label, "-an", "-c:v", "libx264",
            "-pix_fmt", "yuv420p", str(out)]
    out.parent.mkdir(parents=True, exist_ok=True)
    run(cmd)
    if not out.is_file() or out.stat().st_size == 0:
        raise MediaError("No se generó el vídeo unido")
    return out
