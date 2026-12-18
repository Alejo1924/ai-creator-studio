"""Carga de workflows en formato API por nombre desde workflows/ (nunca inline)."""
from __future__ import annotations

import copy
import json
import re
from pathlib import Path
from typing import Any

WORKFLOWS_DIR = Path(__file__).resolve().parents[2] / "workflows"
WATERMARK_CLASS = "AIGeneratedWatermark"
# Sección 7.2: ningún nodo de face swap / identidad de terceros.
FORBIDDEN_CLASS_RE = re.compile(
    r"(reactor|faceswap|face_swap|roop|insightface|instantid|ipadapterfaceid|pulid|inswapper)",
    re.IGNORECASE,
)
_NAME_RE = re.compile(r"^[a-z0-9_]+$")


class WorkflowError(ValueError):
    pass


def validate_workflow(wf: dict[str, Any]) -> None:
    classes = []
    for node_id, node in wf.items():
        cls = node.get("class_type", "") if isinstance(node, dict) else ""
        if not cls:
            raise WorkflowError(f"nodo {node_id} sin class_type (¿no es formato API?)")
        if FORBIDDEN_CLASS_RE.search(cls):
            raise WorkflowError(f"nodo prohibido (face swap): {cls}")
        classes.append(cls)
    if WATERMARK_CLASS not in classes:
        raise WorkflowError("el workflow debe incluir el nodo de watermark 'AI generated'")


def load_workflow(
    name: str,
    params: dict[str, dict[str, Any]] | None = None,
    *,
    directory: Path | None = None,
) -> dict[str, Any]:
    """Carga `<name>.json`, valida y aplica params por título de nodo.

    params = {"Positive": {"text": "..."}, "Sampler": {"seed": 1}}
    """
    if not _NAME_RE.match(name):
        raise WorkflowError(f"nombre de workflow inválido: {name!r}")
    path = (directory or WORKFLOWS_DIR) / f"{name}.json"
    if not path.is_file():
        raise WorkflowError(f"workflow no encontrado: {name}")
    wf: dict[str, Any] = copy.deepcopy(json.loads(path.read_text(encoding="utf-8")))
    validate_workflow(wf)
    for title, values in (params or {}).items():
        matches = [n for n in wf.values() if n.get("_meta", {}).get("title") == title]
        if not matches:
            raise WorkflowError(f"nodo con título {title!r} no existe en {name}")
        for node in matches:
            node["inputs"].update(values)
    return wf
