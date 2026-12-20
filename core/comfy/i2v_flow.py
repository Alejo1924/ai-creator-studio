"""Flujo Wan I2V desde assets aprobados (MH-218). Salida solo a pending/.

El worker pasa `approved` (nombres de assets review_status='approved' leídos de BD, nunca del
body) y el rating del asset origen. Aquí: validación de procedencia, Gate (en el backend),
watermark vía core/media y escritura a pending/. Nada se aprueba ni publica sin revisor (7.4).
"""
from __future__ import annotations

import tempfile
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from core.comfy.motion import build_i2v_workflow, finalize_video
from core.comfy.workflows import WorkflowError, approved_inputs, check_input_name
from core.compliance.gate import JobRequest

_RANK = {"sfw": 0, "adult": 1}


@dataclass(frozen=True)
class I2VResult:
    path: Path | None  # None si no hubo salida con watermark
    watermark_applied: bool
    prompt_id: str | None
    seed: int
    template: str
    input_image: str


def run_i2v(
    backend: Any,
    job: JobRequest,
    *,
    template: str,
    input_image: str,
    seed: int,
    approved: Iterable[str],
    asset_rating: str,
    pending_dir: Path,
) -> I2VResult:
    """Genera un clip I2V. Lanza WorkflowError/ComfyError sin POST si algo no cumple."""
    check_input_name(input_image)
    approved_set = frozenset(approved)
    if input_image not in approved_set:
        raise WorkflowError("input_image no es un asset aprobado del sistema")
    if _RANK.get(job.content_rating, 99) < _RANK.get(asset_rating, 99):
        raise WorkflowError("el rating del job no puede ser menor que el del asset origen")
    wf = build_i2v_workflow(template, input_image, seed)
    with approved_inputs(approved_set):
        res, outputs = backend.run_workflow(wf, job)
    if not outputs:
        return I2VResult(None, False, getattr(res, "prompt_id", None), seed, template, input_image)
    pending_dir.mkdir(parents=True, exist_ok=True)
    stem = f"{Path(input_image).stem}_{template}_{seed}"
    with tempfile.TemporaryDirectory() as tmp:
        raw = Path(tmp) / f"{stem}_raw.mp4"
        raw.write_bytes(outputs[0])
        marked = finalize_video(raw, pending_dir / f"{stem}.mp4")
    return I2VResult(
        marked.path if marked.watermark_applied else None,
        marked.watermark_applied,
        getattr(res, "prompt_id", None),
        seed,
        template,
        input_image,
    )
