"""Enlace con el Compliance Gate real (core/compliance, MH-119; no es de este agente).

Usa core.compliance.gate.evaluate_job(JobRequest, backends) -> GateDecision
(status queued|blocked, backend_id, reasons). El Gate también elige el backend.
Si core.compliance no está disponible, se FALLA CERRADO: todo job queda blocked.
No existe bandera, variable de entorno ni modo para saltar el Gate.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Mapping
from typing import Any, NamedTuple

log = logging.getLogger("gate")

# intended_use (BD/API) -> targets del Gate
_TARGETS = {
    "fanvue_profile": "fanvue_profile_photo",
    "fanvue_banner": "fanvue_banner",
    "fanvue_intro": "fanvue_intro",
    "instagram": "instagram",
    "tiktok": "tiktok",
}
# Únicos valores aceptados; cualquier otro destino se bloquea (nunca targets=()).
VALID_USES = frozenset({"internal", *_TARGETS})


class GateOutcome(NamedTuple):
    allowed: bool
    backend_id: str | None = None
    reasons: tuple[str, ...] = ()


# gate(prompt=, negative_prompt=, content_rating=, intended_use=, apparent_age_min=,
#      backends=[dict de la tabla backends], workflow=None) -> GateOutcome
GateFn = Callable[..., GateOutcome]


def _fail_closed(**_: object) -> GateOutcome:
    return GateOutcome(False, None, ("compliance gate no disponible (fallo cerrado)",))


def load_gate() -> GateFn:
    try:
        from core.compliance.gate import JobRequest, evaluate_job  # type: ignore[import-not-found]
        from core.compliance.routing import Backend  # type: ignore[import-not-found]
    except ImportError:
        return _fail_closed

    def adapter(
        *,
        prompt: str,
        negative_prompt: str,
        content_rating: str,
        intended_use: str,
        apparent_age_min: int,
        backends: list[Mapping[str, Any]],
        workflow: Mapping[str, Any] | None = None,
    ) -> GateOutcome:
        if intended_use not in VALID_USES:
            return GateOutcome(False, None, (f"destino desconocido: {intended_use!r}",))
        known = []
        for b in backends:
            try:
                known.append(Backend(id=str(b["id"]), name=b["name"], type=b["type"],
                                     adult_allowed=b["adult_allowed"], active=b["active"]))
            except ValueError:  # backend incoherente (p. ej. RunPod adult): se excluye
                log.warning("backend %s incoherente: excluido del enrutamiento", b.get("name"))
        targets = (_TARGETS[intended_use],) if intended_use in _TARGETS else ()
        decision = evaluate_job(
            JobRequest(
                content_rating=content_rating,
                prompt=prompt,
                apparent_age_min=apparent_age_min,
                negative_prompt=negative_prompt,
                targets=targets,
                workflow=workflow,
            ),
            known,
        )
        return GateOutcome(decision.status == "queued", decision.backend_id,
                           tuple(decision.reasons))

    return adapter
