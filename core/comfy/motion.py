"""Plantillas de movimiento (workflows/motion.yaml) y armado del workflow Wan I2V."""
from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml

from core.comfy.workflows import (
    WORKFLOWS_DIR,
    WorkflowError,
    approved_inputs,
    check_input_name,
    load_workflow,
)
from core.media.watermark import WatermarkResult, apply_watermark

PLACEHOLDER_IMAGE = "approved_input.png"
FPS = 16
MIN_FRAMES, MAX_FRAMES = 49, 81  # 3 a 5 s a 16 fps


def load_motion_templates(directory: Path | None = None) -> dict[str, dict[str, Any]]:
    path = (directory or WORKFLOWS_DIR) / "motion.yaml"
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    templates: dict[str, dict[str, Any]] = data["templates"]
    for name, t in templates.items():
        if not MIN_FRAMES <= int(t["length"]) <= MAX_FRAMES:
            raise WorkflowError(f"plantilla {name}: el clip debe durar entre 3 y 5 s")
    return templates


def build_i2v_workflow(
    template: str, input_image: str, seed: int, *, directory: Path | None = None
) -> dict[str, Any]:
    """Wan I2V. `input_image` debe cumplir ^[a-z0-9_-]+\\.png$ y, al enviarse, estar declarada
    por el worker con `approved_inputs([...])` (asset approved del sistema); si no, 0 POST."""
    check_input_name(input_image)
    templates = load_motion_templates(directory)
    if template not in templates:
        raise WorkflowError(f"plantilla de movimiento desconocida: {template!r}")
    t = templates[template]
    with approved_inputs([PLACEHOLDER_IMAGE]):  # solo para cargar la plantilla; no se envía
        wf = load_workflow(
            "video_wan_i2v_v1",
            {
                "Positive": {"text": t["prompt"]},
                "Wan I2V": {"length": int(t["length"])},
                "Sampler": {"seed": seed},
            },
            directory=directory,
        )
    for node in wf.values():
        if node["class_type"] == "LoadImage":
            node["inputs"]["image"] = input_image
    return wf


def finalize_video(raw: Path | str, out: Path | str) -> WatermarkResult:
    """Respaldo ffmpeg (core/media): solo el resultado con watermark_applied=True puede aprobarse."""
    return apply_watermark(raw, out)
