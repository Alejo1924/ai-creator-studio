"""Marca visible «AI generated» (sección 7.3). Solo Pillow: sin torch para poder probarla en CI.

La marca no se puede alterar ni dejar invisible: el texto es siempre «AI generated» (cualquier
`text` que llegue desde el workflow se ignora) y la opacidad nunca baja de MIN_OPACITY.
"""
from __future__ import annotations

from typing import NamedTuple

from PIL import Image, ImageDraw, ImageFont

DEFAULT_TEXT = "AI generated"
MIN_OPACITY = 0.3
POSITIONS = ("bottom_right", "bottom_left", "top_right", "top_left", "center")  # = core.comfy.workflows


def _font(size: int) -> ImageFont.ImageFont | ImageFont.FreeTypeFont:
    try:
        return ImageFont.load_default(size=size)
    except TypeError:  # Pillow < 10.1
        return ImageFont.load_default()


class Layout(NamedTuple):
    font: ImageFont.ImageFont | ImageFont.FreeTypeFont
    x: float  # esquina de la banda
    y: float
    bw: float
    bh: float
    text_xy: tuple[float, float]  # origen del texto dentro de la imagen


def layout(size: tuple[int, int], position: str = "bottom_right") -> Layout:
    """Geometría determinista de la marca para una imagen de ese tamaño."""
    if position not in POSITIONS:
        position = "bottom_right"
    w, h = size
    font = _font(max(12, h // 28))
    d = ImageDraw.Draw(Image.new("RGBA", size, (0, 0, 0, 0)))
    l, t, r, b = d.textbbox((0, 0), DEFAULT_TEXT, font=font)
    tw, th = r - l, b - t
    pad = max(4, th // 2)
    bw, bh = tw + 2 * pad, th + 2 * pad
    x = {"left": pad, "right": w - bw - pad, "center": (w - bw) // 2}[
        "center" if position.endswith("center") else position.split("_")[1]
    ]
    y = pad if position.startswith("top") else h - bh - pad
    x, y = max(0, x), max(0, y)
    return Layout(font, x, y, bw, bh, (x + pad - l, y + pad - t))


def stamp(img: Image.Image, position: str = "bottom_right", opacity: float = 0.7) -> Image.Image:
    """Devuelve una copia RGB con «AI generated» sobre una banda semitransparente.

    El texto es FIJO: no hay parámetro para cambiarlo (7.3)."""
    opacity = min(1.0, max(MIN_OPACITY, float(opacity)))
    base = img.convert("RGBA")
    lay = layout(base.size, position)
    overlay = Image.new("RGBA", base.size, (0, 0, 0, 0))
    d = ImageDraw.Draw(overlay)
    d.rectangle((lay.x, lay.y, lay.x + lay.bw, lay.y + lay.bh), fill=(0, 0, 0, int(255 * opacity * 0.6)))
    d.text(lay.text_xy, DEFAULT_TEXT, font=lay.font, fill=(255, 255, 255, int(255 * opacity)))
    return Image.alpha_composite(base, overlay).convert("RGB")


def has_stamp(img: Image.Image, position: str = "bottom_right", opacity: float = 0.7) -> bool:
    """True si la imagen YA lleva la marca de `stamp()` (huella de píxeles). Falla cerrado.

    Reconstruye la geometría y exige: (a) los píxeles centrales del texto son claros
    (>= 255*opacidad) y (b) la banda semitransparente que rodea el texto es oscura
    (<= 255*(1-0.6*opacidad)). Una imagen sin marca no cumple ambas a la vez salvo que ya
    contenga ese mismo texto visible en ese mismo sitio."""
    opacity = min(1.0, max(MIN_OPACITY, float(opacity)))
    rgb = img.convert("RGB")
    lay = layout(rgb.size, position)
    mask = Image.new("L", rgb.size, 0)
    ImageDraw.Draw(mask).text(lay.text_xy, DEFAULT_TEXT, font=lay.font, fill=255)
    luma = rgb.convert("L")
    x0, y0 = int(lay.x), int(lay.y)
    x1, y1 = min(rgb.width, int(lay.x + lay.bw) + 1), min(rgb.height, int(lay.y + lay.bh) + 1)
    core: list[int] = []
    band: list[int] = []
    box = (x0, y0, x1, y1)
    for mv, lv in zip(mask.crop(box).tobytes(), luma.crop(box).tobytes(), strict=True):
        if mv >= 250:
            core.append(lv)
        elif mv == 0:
            band.append(lv)
    if len(core) < 20 or len(band) < 20:
        return False
    text_min = 255 * int(255 * opacity) / 255 - 4
    band_max = 255 * (1 - int(255 * opacity * 0.6) / 255) + 4
    core_ok = sum(1 for v in core if v >= text_min) / len(core)
    band_ok = sum(1 for v in band if v <= band_max) / len(band)
    return core_ok >= 0.95 and band_ok >= 0.95
