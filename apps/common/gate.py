"""Enlace con el Compliance Gate real (core/compliance, MH-119; no es de este agente).

Usa core.compliance.gate.evaluate_job(JobRequest, backends) -> GateDecision
(status queued|blocked, backend_id, reasons). El Gate también elige el backend.
Si core.compliance no está disponible, se FALLA CERRADO: todo job queda blocked.
No existe bandera, variable de entorno ni modo para saltar el Gate.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import Any, NamedTuple

# intended_use (BD/API) -> targets del Gate
_TARGETS = {
    "profile_photo": "fanvue_profile_photo",
    "banner": "fanvue_banner",
    "fanvue_intro": "fanvue_intro",
    "instagram": "instagram",
    "tiktok": "tiktok",
}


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
        known = []
        for b in backends:
            try:
                known.append(Backend(id=str(b["id"]), name=b["name"], type=b["type"],
                                     adult_allowed=b["adult_allowed"], active=b["active"]))
            except ValueError:  # backend incoherente (p. ej. RunPod adult): se excluye
                continue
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
