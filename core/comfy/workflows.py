"""Carga de workflows en formato API por nombre desde workflows/ (nunca inline)."""
from __future__ import annotations

import copy
import json
import re
from pathlib import Path
from typing import Any

WORKFLOWS_DIR = Path(__file__).resolve().parents[2] / "workflows"
WATERMARK_CLASS = "AIGeneratedWatermark"
WATERMARK_TEXT = "AI generated"
SAVE_CLASSES = {"SaveImage", "SaveVideo", "VHS_VideoCombine", "SaveAnimatedWEBP"}
# Sección 7.2: ningún nodo de face swap / identidad de terceros. Fallback local
# (fail-closed) usado si core.compliance aún no está disponible.
FORBIDDEN_CLASS_RE = re.compile(
    r"(reactor|faceswap|face_swap|roop|insightface|instantid|ipadapterfaceid|faceid"
    r"|pulid|inswapper|facefusion|simswap)",
    re.IGNORECASE,
)
_NAME_RE = re.compile(r"^[a-z0-9_]+$")


class WorkflowError(ValueError):
    pass


def find_forbidden_nodes(wf: dict[str, Any]) -> list[str]:
    """Fuente única: core.compliance (MH-119); si no existe aún, regex local."""
    try:
        from core.compliance.blocklist import find_forbidden_nodes as _ff  # type: ignore
    except ImportError:
        _ff = None
    found: list[str] = []
    if _ff is not None:
        found.extend(str(x) for x in _ff(wf))
    for node in wf.values():
        cls = node.get("class_type", "") if isinstance(node, dict) else ""
        if FORBIDDEN_CLASS_RE.search(cls) and cls not in found:
            found.append(cls)
    return found


def _source(link: Any) -> str | None:
    if isinstance(link, list) and len(link) == 2 and isinstance(link[0], (str, int)):
        return str(link[0])
    return None


def validate_workflow(wf: dict[str, Any]) -> None:
    """Valida un workflow antes de cargarlo o enviarlo (sección 7.2 y 7.3)."""
    for node_id, node in wf.items():
        if not isinstance(node, dict) or not node.get("class_type"):
            raise WorkflowError(f"nodo {node_id} sin class_type (¿no es formato API?)")
    forbidden = find_forbidden_nodes(wf)
    if forbidden:
        raise WorkflowError(f"nodos prohibidos (face swap): {', '.join(forbidden)}")
    wm_ids = [i for i, n in wf.items() if n["class_type"] == WATERMARK_CLASS]
    if not wm_ids:
        raise WorkflowError("el workflow debe incluir el nodo de watermark 'AI generated'")
    for wid in wm_ids:
        inputs = wf[wid].get("inputs", {})
        if _source(inputs.get("image")) is None and _source(inputs.get("images")) is None:
            raise WorkflowError("el nodo de watermark no está conectado a la generación")
        if inputs.get("text") != WATERMARK_TEXT:
            raise WorkflowError("el texto del watermark debe ser 'AI generated'")
    saves = [n for n in wf.values() if n["class_type"] in SAVE_CLASSES]
    if not saves:
        raise WorkflowError("el workflow no tiene nodo de guardado")
    for n in saves:
        if not _upstream(wf, n) & set(wm_ids):
            raise WorkflowError("el guardado debe tomar su entrada del nodo de watermark")


def _upstream(wf: dict[str, Any], node: dict[str, Any]) -> set[str]:
    """Ids de todos los nodos aguas arriba de `node` (sigue los enlaces de entrada)."""
    seen: set[str] = set()
    stack = [node]
    while stack:
        for v in stack.pop().get("inputs", {}).values():
            src = _source(v)
            if src is not None and src not in seen and src in wf:
                seen.add(src)
                stack.append(wf[src])
    return seen


def load_workflow(
    name: str,
    params: dict[str, dict[str, Any]] | None = None,
    *,
    directory: Path | None = None,
) -> dict[str, Any]:
    """Carga `<name>.json`, aplica params por título de nodo y valida.

    params = {"Positive": {"text": "..."}, "Sampler": {"seed": 1}}
    El nodo de watermark no admite params.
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
            if node["class_type"] == WATERMARK_CLASS:
                raise WorkflowError("no se permiten params sobre el nodo de watermark")
            node["inputs"].update(values)
    validate_workflow(wf)
    return wf
