"""Post-proceso del clip I2V real: 9:16, recorte, watermark de respaldo y muestra para el dueño.

Orden fijo: recorte/escala -> watermark «AI generated» (siempre, tras el recorte para que no
se pierda en el borde) -> verificación con has_watermark -> empaquetado de muestra.
No hay opción para omitir el watermark. La salida es una muestra de revisión: NO es un asset
approved ni se publica; sigue requiriendo revisión humana (sección 7.4).
"""
from __future__ import annotations

import hashlib
import json
import tempfile
from dataclasses import dataclass
from pathlib import Path

from core.media._ffmpeg import MediaError, ensure_input, probe_duration, require_binary, run
from core.media.watermark import apply_watermark, has_watermark

W, H = 1080, 1920
VIDEO_EXTS = {".mp4", ".mov", ".mkv", ".webm"}


@dataclass(frozen=True)
class SamplePackage:
    video: Path
    poster: Path
    manifest: Path
    watermark_applied: bool


def build_vertical_filter(focus_x: float = 0.5, focus_y: float = 0.5) -> str:
    """Recorte 9:16 sin deformar (focus_x/focus_y en 0..1 eligen la zona) y escala a 1080x1920."""
    if not (0.0 <= focus_x <= 1.0 and 0.0 <= focus_y <= 1.0):
        raise MediaError("focus_x/focus_y deben estar entre 0 y 1")
    cw, ch = "min(iw\\,ih*9/16)", "min(ih\\,iw*16/9)"
    return (f"crop=w={cw}:h={ch}:x=(iw-out_w)*{focus_x}:y=(ih-out_h)*{focus_y},"
            f"scale={W}:{H}:flags=lanczos,setsar=1,format=yuv420p")


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def postprocess_i2v(clip: Path | str, out_dir: Path | str, *, name: str = "i2v_sample",
                    focus_x: float = 0.5, focus_y: float = 0.5,
                    max_seconds: float | None = None) -> SamplePackage:
    src, out_dir = Path(clip), Path(out_dir)
    ensure_input(src)
    if src.suffix.lower() not in VIDEO_EXTS:
        raise MediaError(f"Formato de vídeo no soportado: {src.suffix}")
    if "approved" in {p.lower() for p in out_dir.parts}:
        raise MediaError("La muestra no puede escribirse en approved/")
    out_dir.mkdir(parents=True, exist_ok=True)
    video = out_dir / f"{name}.mp4"
    poster = out_dir / f"{name}_poster.jpg"
    manifest = out_dir / f"{name}.json"

    with tempfile.TemporaryDirectory(prefix="i2v_post_") as tmp:
        norm = Path(tmp) / "norm.mp4"
        cmd = [require_binary("ffmpeg"), "-y", "-v", "error", "-i", str(src)]
        if max_seconds is not None:
            if max_seconds <= 0:
                raise MediaError("max_seconds debe ser > 0")
            cmd += ["-t", f"{max_seconds}"]
        cmd += ["-vf", build_vertical_filter(focus_x, focus_y), "-c:v", "libx264", "-crf", "18",
                "-preset", "medium", "-c:a", "aac", "-movflags", "+faststart", "-map_metadata",
                "-1", str(norm)]
        run(cmd)
        # Siempre se quema la marca tras el recorte (respaldo), aunque el workflow ya la tuviera.
        apply_watermark(norm, video)

    if not has_watermark(video):
        video.unlink(missing_ok=True)
        raise MediaError("La muestra no quedó marcada «AI generated»; se descarta")

    run([require_binary("ffmpeg"), "-y", "-v", "error", "-ss", "0.5", "-i", str(video),
         "-frames:v", "1", "-q:v", "2", str(poster)])
    manifest.write_text(json.dumps({
        "source_sha256": _sha256(src),
        "output": video.name,
        "width": W, "height": H,
        "duration_s": round(probe_duration(video), 2),
        "watermark_applied": True,
        "status": "muestra de revisión: no aprobada, no publicable sin revisión humana",
    }, indent=2, ensure_ascii=False), encoding="utf-8")
    return SamplePackage(video=video, poster=poster, manifest=manifest, watermark_applied=True)
