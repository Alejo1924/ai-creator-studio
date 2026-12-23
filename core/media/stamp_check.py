"""¿La imagen ya trae la marca «AI generated» del nodo del workflow? (sección 7.3).

Evita marcar dos veces (nodo del workflow + respaldo ffmpeg) sin perder la verificación por
píxeles: la marca del workflow se reconoce por su huella (geometría y contraste exactos del nodo).
Falla cerrado: ante cualquier duda devuelve False y entonces se aplica la marca de respaldo, que se
verifica contra la copia sin marca (core/media/image_check, >= 300 px).
"""
from __future__ import annotations

import importlib.util
from functools import lru_cache
from pathlib import Path
from types import ModuleType

from PIL import Image

STAMP_FILE = (Path(__file__).resolve().parents[2]
              / "workflows/comfy_nodes/ai_generated_watermark/stamp.py")


@lru_cache(maxsize=1)
def _stamp_module() -> ModuleType:
    spec = importlib.util.spec_from_file_location("acs_watermark_stamp", STAMP_FILE)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"no se pudo cargar {STAMP_FILE}")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def has_workflow_stamp(path: Path | str, position: str = "bottom_right",
                       opacity: float = 0.7) -> bool:
    try:
        with Image.open(path) as im:
            return bool(_stamp_module().has_stamp(im, position, opacity))
    except Exception:  # noqa: BLE001 - falla cerrado: sin huella => se aplica el respaldo
        return False
