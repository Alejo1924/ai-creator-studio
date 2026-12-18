"""Adaptadores de backend y enrutamiento por clasificación (sección 7.5)."""
from __future__ import annotations

from collections.abc import Iterable
from typing import Any


class BackendBlocked(RuntimeError):
    """Ningún backend activo permitido para el job: queda status=blocked."""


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

    def run_workflow(self, workflow: dict[str, Any]) -> tuple[Any, list[bytes]]:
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


def select_backend(content_rating: str, backends: Iterable[Backend]) -> Backend:
    """Elige backend activo; un job adult solo va a adult_allowed=True."""
    if content_rating not in ("sfw", "adult"):
        raise BackendBlocked(f"content_rating desconocido: {content_rating!r}")
    for b in backends:
        if not b.active:
            continue
        if content_rating == "adult" and not b.adult_allowed:
            continue
        return b
    raise BackendBlocked(f"sin backend activo apto para {content_rating}")
