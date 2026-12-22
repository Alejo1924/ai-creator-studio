"""Marca visible «AI generated» (sección 7.3). Solo Pillow: sin torch para poder probarla en CI.

La marca no se puede alterar ni dejar invisible: el texto es siempre «AI generated» (cualquier
`text` que llegue desde el workflow se ignora) y la opacidad nunca baja de MIN_OPACITY.
"""
from __future__ import annotations

from PIL import Image, ImageDraw, ImageFont

DEFAULT_TEXT = "AI generated"
MIN_OPACITY = 0.3
POSITIONS = ("bottom_right", "bottom_left", "top_right", "top_left", "center")  # = core.comfy.workflows


def _font(size: int) -> ImageFont.ImageFont | ImageFont.FreeTypeFont:
    try:
        return ImageFont.load_default(size=size)
    except TypeError:  # Pillow < 10.1
        return ImageFont.load_default()


def stamp(img: Image.Image, position: str = "bottom_right", opacity: float = 0.7) -> Image.Image:
    """Devuelve una copia RGB con «AI generated» sobre una banda semitransparente.

    El texto es FIJO: no hay parámetro para cambiarlo (7.3)."""
    text = DEFAULT_TEXT
    if position not in POSITIONS:
        position = "bottom_right"
    opacity = min(1.0, max(MIN_OPACITY, float(opacity)))
    base = img.convert("RGBA")
    w, h = base.size
    font = _font(max(12, h // 28))
    overlay = Image.new("RGBA", base.size, (0, 0, 0, 0))
    d = ImageDraw.Draw(overlay)
    l, t, r, b = d.textbbox((0, 0), text, font=font)
    tw, th = r - l, b - t
    pad = max(4, th // 2)
    bw, bh = tw + 2 * pad, th + 2 * pad
    x = {"left": pad, "right": w - bw - pad, "center": (w - bw) // 2}[
        "center" if position.endswith("center") else position.split("_")[1]
    ]
    y = pad if position.startswith("top") else h - bh - pad
    x, y = max(0, x), max(0, y)
    d.rectangle((x, y, x + bw, y + bh), fill=(0, 0, 0, int(255 * opacity * 0.6)))
    d.text((x + pad - l, y + pad - t), text, font=font, fill=(255, 255, 255, int(255 * opacity)))
    return Image.alpha_composite(base, overlay).convert("RGB")
