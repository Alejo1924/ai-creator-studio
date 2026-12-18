"""Plantillas de movimiento (workflows/motion.yaml) y armado del workflow Wan I2V."""
from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml

from core.comfy.workflows import WORKFLOWS_DIR, WorkflowError, load_workflow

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
    """Wan I2V desde una imagen aprobada (nombre de archivo en input/) y una plantilla."""
    templates = load_motion_templates(directory)
    if template not in templates:
        raise WorkflowError(f"plantilla de movimiento desconocida: {template!r}")
    t = templates[template]
    return load_workflow(
        "video_wan_i2v_v1",
        {
            "Input image": {"image": input_image},
            "Positive": {"text": t["prompt"]},
            "Wan I2V": {"length": int(t["length"])},
            "Sampler": {"seed": seed},
        },
        directory=directory,
    )
