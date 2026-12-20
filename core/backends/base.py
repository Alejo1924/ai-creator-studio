"""Adaptadores de backend. El enrutamiento vive en core.compliance.routing.select_backend."""
from __future__ import annotations

from typing import Any

from core.compliance.gate import JobRequest
from core.compliance.routing import Backend as GateBackend


class Backend:
    type: str = "base"

    def __init__(
        self, name: str, endpoint: str, *, adult_allowed: bool = False, active: bool = True
    ) -> None:
        self.name = name
        self.endpoint = endpoint
        self._adult_allowed = adult_allowed
        self.active = active

    @property
    def adult_allowed(self) -> bool:
        return self._adult_allowed

    @adult_allowed.setter
    def adult_allowed(self, value: bool) -> None:
        self._adult_allowed = value

    def to_gate(self) -> GateBackend:
        """Descriptor para el Compliance Gate (RunPod con adult_allowed=True lanza ValueError)."""
        return GateBackend(
            id=self.name,
            name=self.name,
            type=self.type,
            adult_allowed=self.adult_allowed,
            active=self.active,
        )

    def run_workflow(self, workflow: dict[str, Any], job: JobRequest) -> tuple[Any, list[bytes]]:
        raise NotImplementedError


class RunPodBackend(Backend):
    """RunPod prohíbe 18+ en sus ToS: adult_allowed es SIEMPRE False."""

    def __init__(self, name: str, endpoint: str, *, active: bool = True, **kw: Any) -> None:
        if kw.get("adult_allowed"):
            raise ValueError("los backends RunPod siempre tienen adult_allowed=False")
        super().__init__(name, endpoint, adult_allowed=False, active=active)

    @property
    def adult_allowed(self) -> bool:
        return False

    @adult_allowed.setter
    def adult_allowed(self, value: bool) -> None:
        if value:
            raise ValueError("los backends RunPod siempre tienen adult_allowed=False")
