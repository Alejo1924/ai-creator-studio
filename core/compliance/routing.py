"""Enrutamiento por clasificación (SPEC sección 7, req. 5)."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass


def _is_runpod(backend_type: str, name: str) -> bool:
    return "runpod" in backend_type.casefold() or "runpod" in name.casefold()


@dataclass(frozen=True)
class Backend:
    id: str
    name: str
    type: str
    adult_allowed: bool
    active: bool = True

    def __post_init__(self) -> None:
        # RunPod se registra SIEMPRE con adult_allowed=false.
        if _is_runpod(self.type, self.name) and self.adult_allowed:
            raise ValueError("un backend RunPod no puede tener adult_allowed=true")


def select_backend(content_rating: str, backends: Iterable[Backend]) -> Backend | None:
    """Primer backend activo apto; para no-sfw exige adult_allowed. None => blocked.

    Cualquier clasificación distinta de 'sfw' se trata como adult (fail-closed).
    """
    needs_adult = content_rating != "sfw"
    for b in backends:
        if not b.active:
            continue
        if needs_adult and (not b.adult_allowed or _is_runpod(b.type, b.name)):
            continue
        return b
    return None
