"""Enlace con el Compliance Gate (MH-119, core/compliance — no es de este agente).

Contrato esperado (a confirmar con studio-arquitectura, MH-123):

    core.compliance.gate.check_job(*, prompt, negative_prompt, content_rating,
                                   intended_use, apparent_age_min) -> (allowed, reason)

Si el Gate no está disponible, se FALLA CERRADO: todo job queda blocked.
No existe bandera, variable de entorno ni modo para saltar el Gate.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import NamedTuple


class GateResult(NamedTuple):
    allowed: bool
    reason: str | None = None


GateFn = Callable[..., GateResult]


def _fail_closed(**_: object) -> GateResult:
    return GateResult(False, "compliance gate no disponible (fallo cerrado)")


def load_gate() -> GateFn:
    try:
        from core.compliance.gate import check_job  # type: ignore[import-not-found]
    except ImportError:
        return _fail_closed

    def adapter(**kw: object) -> GateResult:
        res = check_job(**kw)
        if isinstance(res, tuple):
            return GateResult(bool(res[0]), res[1] if len(res) > 1 else None)
        return GateResult(bool(getattr(res, "allowed", False)), getattr(res, "reason", None))

    return adapter
