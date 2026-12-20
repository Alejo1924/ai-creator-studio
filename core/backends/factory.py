"""Fábrica de backends RunPod a partir de un mapa de variables que pasa quien llama
(p. ej. os.environ). Este módulo NO lee archivos de variables ni guarda la clave.

- RUNPOD_API_KEY vacía => MockRunPodBackend (nunca se contacta a RunPod).
- RUNPOD_MAX_COST_PER_JOB_USD (def. 3): tope por job; valor inválido o <= 0 falla cerrado.
- RUNPOD_COST_PER_HOUR_USD: tarifa configurada por el dueño (sin ella no hay tope estimable).
"""
from __future__ import annotations

import math
from collections.abc import Mapping
from typing import Any

from core.backends.base import RunPodBackend
from core.backends.cost import CostSink, Rate
from core.backends.mock import MockRunPodBackend
from core.backends.runpod_pod import RunPodPodBackend
from core.backends.runpod_serverless import RunPodServerlessBackend

DEFAULT_MAX_COST_PER_JOB_USD = 3.0


def _positive(env: Mapping[str, str], key: str, default: float | None) -> float | None:
    raw = (env.get(key) or "").strip()
    if not raw:
        return default
    try:
        val = float(raw)
    except ValueError as e:
        raise ValueError(f"{key} inválida") from e
    if not math.isfinite(val) or val <= 0:
        raise ValueError(f"{key} debe ser un número > 0")
    return val


def build_runpod_backend(
    kind: str,
    name: str,
    endpoint: str,
    env: Mapping[str, str],
    *,
    cost_sink: CostSink | None = None,
    **kw: Any,
) -> RunPodBackend:
    if kind not in ("runpod_pod", "runpod_serverless"):
        raise ValueError(f"tipo de backend RunPod desconocido: {kind}")
    cap = _positive(env, "RUNPOD_MAX_COST_PER_JOB_USD", DEFAULT_MAX_COST_PER_JOB_USD)
    api_key = (env.get("RUNPOD_API_KEY") or "").strip()
    if not api_key:
        return MockRunPodBackend(name, kind)
    rate_val = _positive(env, "RUNPOD_COST_PER_HOUR_USD", None)
    if rate_val is None:  # clave real sin tarifa: no se puede aplicar el tope => falla cerrado
        raise ValueError("RUNPOD_COST_PER_HOUR_USD es obligatoria con una RUNPOD_API_KEY real")
    rate = Rate(rate_val, verified=env.get("RUNPOD_RATE_VERIFIED", "").lower() == "true")
    if kind == "runpod_serverless":
        return RunPodServerlessBackend(
            name, endpoint, api_key=api_key, rate=rate, max_cost_usd=cap, cost_sink=cost_sink, **kw
        )
    return RunPodPodBackend(name, endpoint, rate=rate, max_cost_usd=cap, cost_sink=cost_sink, **kw)
