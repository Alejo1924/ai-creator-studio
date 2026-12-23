"""Carga de workflows en formato API por nombre desde workflows/ (nunca inline)."""
from __future__ import annotations

import copy
import json
import re
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path
from typing import Any

from core.compliance.blocklist import find_forbidden_nodes

WORKFLOWS_DIR = Path(__file__).resolve().parents[2] / "workflows"
WATERMARK_CLASS = "AIGeneratedWatermark"
WATERMARK_TEXT = "AI generated"
WATERMARK_MIN_OPACITY = 0.3
WATERMARK_POSITIONS = frozenset({"bottom_right", "bottom_left", "top_right", "top_left", "center"})
SAVE_CLASSES = frozenset({"SaveImage", "SaveVideo"})
# Lista cerrada de nodos (req. 2 y 3): cualquier otro class_type se rechaza, lo que
# excluye face swap, IPAdapter/referencias de terceros y salidas sin watermark
# (PreviewImage, SaveImageWebsocket...). Ampliarla requiere revisión de compliance.
# LoadImage / CLIPVision* / WanImageToVideo NO están: se reintroducen en MH-133 (I2V)
# con validación de procedencia de la imagen de entrada.
ALLOWED_CLASSES = frozenset(
    {
        "CheckpointLoaderSimple", "LoraLoader", "CLIPTextEncode", "EmptyLatentImage",
        "KSampler", "VAEDecode", "UNETLoader", "CLIPLoader", "VAELoader",
        "CreateVideo", "FluxGuidance", WATERMARK_CLASS, *SAVE_CLASSES,
    }
)
_NAME_RE = re.compile(r"^[a-z0-9_]+$")

# I2V (MH-133): estos nodos solo valen si toda imagen de entrada (LoadImage) es un asset
# aprobado del propio sistema declarado por el worker con `approved_inputs(...)` (req. 2).
I2V_CLASSES = frozenset({"LoadImage", "CLIPVisionLoader", "CLIPVisionEncode", "WanImageToVideo"})
INPUT_IMAGE_RE = re.compile(r"^[a-z0-9_-]+\.png$")
_APPROVED: ContextVar[frozenset[str]] = ContextVar("approved_inputs", default=frozenset())


def check_input_name(name: Any) -> str:
    if not isinstance(name, str) or not INPUT_IMAGE_RE.fullmatch(name):
        raise WorkflowError("input_image inválida: debe cumplir ^[a-z0-9_-]+\\.png$")
    return name


@contextmanager
def approved_inputs(names: Iterable[str]) -> Iterator[None]:
    """El worker declara las imágenes de assets approved del sistema (review_status='approved')."""
    token = _APPROVED.set(frozenset(check_input_name(n) for n in names))
    try:
        yield
    finally:
        _APPROVED.reset(token)


class WorkflowError(ValueError):
    pass


def _source(link: Any) -> str | None:
    if isinstance(link, list) and len(link) == 2 and isinstance(link[0], (str, int)):
        return str(link[0])
    return None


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


def validate_workflow(wf: dict[str, Any]) -> None:
    """Valida un workflow antes de cargarlo o enviarlo (sección 7.2 y 7.3)."""
    for node_id, node in wf.items():
        if not isinstance(node, dict) or not node.get("class_type"):
            raise WorkflowError(f"nodo {node_id} sin class_type (¿no es formato API?)")
    forbidden = find_forbidden_nodes(wf)
    if forbidden:
        raise WorkflowError("; ".join(forbidden))
    approved = _APPROVED.get()
    for node in wf.values():
        cls = node["class_type"]
        if cls not in ALLOWED_CLASSES and cls not in I2V_CLASSES:
            raise WorkflowError(f"nodo no permitido: {cls}")
        if cls == "LoadImage":
            name = check_input_name(node.get("inputs", {}).get("image"))
            if name not in approved:
                raise WorkflowError("input_image no es un asset aprobado del sistema")
    wm_ids = [i for i, n in wf.items() if n["class_type"] == WATERMARK_CLASS]
    if not wm_ids:
        raise WorkflowError("el workflow debe incluir el nodo de watermark 'AI generated'")
    for wid in wm_ids:
        inputs = wf[wid].get("inputs", {})
        if _source(inputs.get("image")) is None:
            raise WorkflowError("el nodo de watermark no está conectado a la generación")
        if inputs.get("text") != WATERMARK_TEXT:
            raise WorkflowError("el texto del watermark debe ser 'AI generated'")
        opacity = inputs.get("opacity")
        if (
            isinstance(opacity, bool)
            or not isinstance(opacity, (int, float))
            or not WATERMARK_MIN_OPACITY <= opacity <= 1
        ):
            raise WorkflowError(f"opacity del watermark debe estar en [{WATERMARK_MIN_OPACITY}, 1]")
        if inputs.get("position") not in WATERMARK_POSITIONS:
            raise WorkflowError("position del watermark fuera de la lista permitida")
    saves = [n for n in wf.values() if n["class_type"] in SAVE_CLASSES]
    if not saves:
        raise WorkflowError("el workflow no tiene nodo de guardado")
    for n in saves:
        if not _upstream(wf, n) & set(wm_ids):
            raise WorkflowError("el guardado debe tomar su entrada del nodo de watermark")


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
