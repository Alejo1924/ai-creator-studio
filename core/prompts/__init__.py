"""Prompt Builder: plantillas Jinja2 + variables (esquema de MH-208: fixed_descriptor/positive/
negative/variables). Solo SFW. El texto pasa por find_violations; después el job SIEMPRE se
evalúa en el Compliance Gate (apps.common.service.create_job)."""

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

from core.compliance.blocklist import find_violations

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
    if not isinstance(data, dict) or not isinstance(data.get("positive"), str):
        raise PromptError(f"plantilla mal formada: {name}")
    if data.get("content_rating", "sfw") != "sfw":
        raise PromptError(f"plantilla no SFW: {name}")
    return data


def build_prompt(
    name: str, trigger: str, seed: int, overrides: dict[str, str] | None = None
) -> BuiltPrompt:
    """Variables elegidas de forma determinista por `seed`; `overrides` solo admite valores de
    las listas de la plantilla. `trigger` queda disponible como {{ trigger }}."""
    if not _TRIGGER.match(trigger or ""):
        raise PromptError("trigger del LoRA vacío o con caracteres no permitidos")
    tpl = load_template(name)
    variables: dict[str, list[str]] = tpl.get("variables") or {}
    rng = random.Random(seed)
    chosen = {k: rng.choice(variables[k]) for k in sorted(variables) if variables[k]}
    if len(chosen) != len(variables):
        raise PromptError("variable sin opciones")
    for key, value in (overrides or {}).items():
        if key not in variables or value not in variables[key]:
            raise PromptError(f"override no permitido: {key}")
        chosen[key] = value
    ctx = {"trigger": trigger, "fixed_descriptor": " ".join(str(tpl.get("fixed_descriptor", "")).split()),
           **chosen}
    try:
        text = " ".join(_ENV.from_string(tpl["positive"]).render(**ctx).split())
    except TemplateError as exc:
        raise PromptError(f"plantilla inválida: {exc}") from exc
    violations = find_violations(text)
    if violations:
        raise PromptError("el prompt incumple la blocklist: " + "; ".join(violations))
    return BuiltPrompt(text, " ".join(str(tpl.get("negative", "")).split()), chosen)
