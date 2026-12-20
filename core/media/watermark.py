"""Watermark «AI generated» de respaldo (sección 7.3). Obligatorio: sin opción de omitirlo.

No hay parámetro, bandera ni configuración para desactivarlo. Solo un resultado con
watermark_applied=True (tras ejecutar ffmpeg con éxito) permite continuar hacia approved.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from core.media._ffmpeg import MediaError, ensure_input, require_binary, run

WATERMARK_TEXT = "AI generated"
IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp"}
VIDEO_EXTS = {".mp4", ".mov", ".mkv", ".webm"}


@dataclass(frozen=True)
class WatermarkResult:
    path: Path
    watermark_applied: bool

    @property
    def applied(self) -> bool:  # nombre del contrato 03-storage-r2
        return self.watermark_applied


def has_watermark(path: Path | str) -> bool:
    """True solo si el metadato comment == «AI generated». Falta o ilegible => False."""
    path = Path(path)
    ensure_input(path)
    try:
        out = run([require_binary("ffprobe"), "-v", "error", "-show_entries",
                   "format_tags=comment", "-of", "default=nw=1:nk=1", str(path)])
    except MediaError:
        return False
    return out.strip() == WATERMARK_TEXT


def build_drawtext_filter(fontfile: str | None = None) -> str:
    font = f"fontfile={fontfile}:" if fontfile else ""
    return (f"drawtext={font}text='{WATERMARK_TEXT}':fontcolor=white@0.85:"
            "fontsize=h/28:box=1:boxcolor=black@0.45:boxborderw=8:"
            "x=w-text_w-20:y=h-text_h-20")


def apply_watermark(src: Path | str, out: Path | str, *, fontfile: str | None = None
                    ) -> WatermarkResult:
    src, out = Path(src), Path(out)
    ensure_input(src)
    ext = src.suffix.lower()
    if ext not in IMAGE_EXTS | VIDEO_EXTS:
        raise MediaError(f"Formato no soportado: {ext}")
    if src.resolve() == out.resolve():
        raise MediaError("La salida debe ser distinta de la entrada")
    cmd = [require_binary("ffmpeg"), "-y", "-v", "error", "-i", str(src),
           "-vf", build_drawtext_filter(fontfile), "-metadata", f"comment={WATERMARK_TEXT}"]
    if ext in VIDEO_EXTS:
        cmd += ["-c:a", "copy"]
    else:
        cmd += ["-frames:v", "1"]
    cmd.append(str(out))
    out.parent.mkdir(parents=True, exist_ok=True)
    run(cmd)
    if not out.is_file() or out.stat().st_size == 0:
        raise MediaError("El watermark no produjo salida; el asset no puede aprobarse")
    return WatermarkResult(path=out, watermark_applied=True)
