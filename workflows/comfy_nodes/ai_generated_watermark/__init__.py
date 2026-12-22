"""Nodo ComfyUI `AIGeneratedWatermark`: marca visible «AI generated» dentro del workflow.

Se copia a ComfyUI/custom_nodes/ai_generated_watermark/ al construir la imagen. Sin red, sin
modelos y sin nada de rostros de terceros.
"""
from __future__ import annotations

import numpy as np
import torch
from PIL import Image

from .stamp import DEFAULT_TEXT, MIN_OPACITY, POSITIONS, stamp


class AIGeneratedWatermark:
    CATEGORY = "acs/compliance"
    FUNCTION = "apply"
    RETURN_TYPES = ("IMAGE",)

    @classmethod
    def INPUT_TYPES(cls) -> dict:
        return {"required": {
            "image": ("IMAGE",),
            "text": ("STRING", {"default": DEFAULT_TEXT}),
            "position": (list(POSITIONS), {"default": "bottom_right"}),
            "opacity": ("FLOAT", {"default": 0.7, "min": MIN_OPACITY, "max": 1.0, "step": 0.05}),
        }}

    def apply(self, image: torch.Tensor, text: str, position: str, opacity: float):
        out = []
        for frame in image:  # [H, W, C] float 0..1; sirve para imágenes y fotogramas de video
            arr = (frame.cpu().numpy().clip(0, 1) * 255).astype(np.uint8)
            res = stamp(Image.fromarray(arr), position, opacity)  # `text` se ignora: texto fijo
            out.append(torch.from_numpy(np.asarray(res).astype(np.float32) / 255.0))
        return (torch.stack(out),)


NODE_CLASS_MAPPINGS = {"AIGeneratedWatermark": AIGeneratedWatermark}
NODE_DISPLAY_NAME_MAPPINGS = {"AIGeneratedWatermark": "AI generated watermark"}
