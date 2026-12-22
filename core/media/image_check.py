"""Verificación de la marca «AI generated» en IMÁGENES por píxeles (sección 7.3).

PNG/JPG no conservan el metadato `comment`, así que has_watermark() (metadato) no sirve para
imágenes. Aquí se compara la imagen marcada contra su original: la marca debe haber cambiado
una cantidad mínima de píxeles. Falla cerrado: sin original, tamaño distinto, ilegible o pocos
píxeles distintos => NO hay marca. La verificación de vídeo (has_watermark) no cambia.
"""
from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageChops

from core.media._ffmpeg import MediaError, ensure_input
from core.media.watermark import IMAGE_EXTS, WatermarkResult, apply_watermark

MIN_DIFF_PIXELS = 300  # el recuadro + texto de la marca cambia miles de píxeles
PIXEL_THRESHOLD = 8    # por canal, para ignorar ruido de recompresión JPG


def count_diff_pixels(original: Path | str, marked: Path | str) -> int:
    """Píxeles que difieren entre original y marcada. Tamaños distintos => MediaError."""
    try:
        with Image.open(original) as a, Image.open(marked) as b:
            ra, rb = a.convert("RGB"), b.convert("RGB")
    except OSError as exc:
        raise MediaError(f"Imagen ilegible: {exc}") from exc
    if ra.size != rb.size:
        raise MediaError("La imagen marcada tiene distinto tamaño que el original")
    diff = ImageChops.difference(ra, rb).convert("L")
    mask = diff.point(lambda v: 255 if v > PIXEL_THRESHOLD else 0)
    return int(mask.histogram()[255])


def has_image_watermark(original: Path | str, marked: Path | str,
                        min_diff_pixels: int = MIN_DIFF_PIXELS) -> bool:
    """True solo si la marca cambió >= min_diff_pixels píxeles. Cualquier fallo => False."""
    if min_diff_pixels < MIN_DIFF_PIXELS:
        raise MediaError(f"El umbral mínimo no puede bajar de {MIN_DIFF_PIXELS} píxeles")
    try:
        return count_diff_pixels(original, marked) >= min_diff_pixels
    except MediaError:
        return False


def mark_image_verified(src: Path | str, out: Path | str, *, remove_source: bool = False,
                        fontfile: str | None = None) -> WatermarkResult:
    """Aplica la marca de respaldo y la verifica por píxeles; si falla borra la copia sin marca.

    remove_source=True elimina el original sin marca solo cuando la verificación fue OK.
    """
    src, out = Path(src), Path(out)
    ensure_input(src)
    if src.suffix.lower() not in IMAGE_EXTS:
        raise MediaError(f"No es una imagen soportada: {src.suffix}")
    try:
        apply_watermark(src, out, fontfile=fontfile)
        ok = has_image_watermark(src, out)
    except MediaError:
        out.unlink(missing_ok=True)
        raise
    if not ok:
        out.unlink(missing_ok=True)  # nunca queda una copia sin marca como resultado
        raise MediaError("La imagen no quedó marcada «AI generated»; se descarta")
    if remove_source:
        src.unlink(missing_ok=True)
    return WatermarkResult(path=out, watermark_applied=True)
