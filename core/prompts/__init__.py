"""Prompt Builder: plantillas Jinja2 + variables (SPEC sec. 8). Solo SFW.

Mecanismo únicamente: el contenido de las plantillas es neutro. El resultado SIEMPRE se
evalúa después en el Compliance Gate (apps.common.service.create_job); este módulo no
decide nada de cumplimiento y no ofrece clasificación distinta de 'sfw'.
"""

from __future__ import annotations

import random
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml
from jinja2 import StrictUndefined
from jinja2.exceptions import TemplateError
from jinja2.sandbox import SandboxedEnvironment

TEMPLATES_DIR = Path(__file__).resolve().parent
_NAME = re.compile(r"^[a-z0-9_]+$")
_TRIGGER = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_ .-]{0,63}$")
_ENV = SandboxedEnvironment(undefined=StrictUndefined, autoescape=False)


class PromptError(ValueError):
    pass


@dataclass(frozen=True)
class BuiltPrompt:
    prompt: str
    negative_prompt: str
    variables: dict[str, str]
    content_rating: str = "sfw"  # fijo: el Prompt Builder solo produce SFW


def load_template(name: str) -> dict[str, Any]:
    if not _NAME.match(name):
        raise PromptError(f"nombre de plantilla inválido: {name!r}")
    try:
        data = yaml.safe_load((TEMPLATES_DIR / f"{name}.yaml").read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError) as exc:
        raise PromptError(f"plantilla no disponible: {name}") from exc
    if not isinstance(data, dict) or not isinstance(data.get("template"), str):
        raise PromptError(f"plantilla mal formada: {name}")
    return data


def build_prompt(
    name: str, trigger: str, seed: int, overrides: dict[str, str] | None = None
) -> BuiltPrompt:
    """Elige variables de forma determinista según `seed`; `overrides` solo admite valores
    que ya estén en la lista de la plantilla."""
    if not _TRIGGER.match(trigger or ""):
        raise PromptError("trigger del LoRA vacío o con caracteres no permitidos")
    tpl = load_template(name)
    variables: dict[str, list[str]] = tpl.get("variables") or {}
    rng = random.Random(seed)
    chosen: dict[str, str] = {}
    for key in sorted(variables):
        options = variables[key]
        if not options:
            raise PromptError(f"variable sin opciones: {key}")
        chosen[key] = rng.choice(options)
    for key, value in (overrides or {}).items():
        if key not in variables or value not in variables[key]:
            raise PromptError(f"override no permitido: {key}")
        chosen[key] = value
    try:
        text = _ENV.from_string(tpl["template"]).render(trigger=trigger, **chosen)
    except TemplateError as exc:
        raise PromptError(f"plantilla inválida: {exc}") from exc
    return BuiltPrompt(" ".join(text.split()), " ".join(str(tpl.get("negative", "")).split()),
                       chosen)
