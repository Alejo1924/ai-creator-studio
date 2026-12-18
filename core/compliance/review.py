"""Reglas de aprobación de assets (SPEC sección 7, req. 3, 4 y 6)."""

from __future__ import annotations

from dataclasses import dataclass

from core.compliance.gate import PUBLIC_SFW_TARGETS


class ComplianceError(Exception):
    """Operación rechazada por incumplir la sección 7."""


@dataclass(frozen=True)
class AssetState:
    watermark_applied: bool
    content_rating: str
    targets: tuple[str, ...] = ()


def can_approve_asset(
    asset: AssetState, reviewer: str | None, explicit_action: bool
) -> list[str]:
    """Motivos que impiden aprobar (lista vacía = se puede)."""
    problems: list[str] = []
    if asset.watermark_applied is not True:
        problems.append("watermark_applied debe ser true")
    if not explicit_action or not (reviewer and reviewer.strip()):
        problems.append("se requiere acción explícita de un revisor humano")
    if asset.content_rating != "sfw" and PUBLIC_SFW_TARGETS.intersection(asset.targets):
        problems.append("destino público exige sfw")
    return problems


def require_approvable(
    asset: AssetState, reviewer: str | None, explicit_action: bool
) -> None:
    problems = can_approve_asset(asset, reviewer, explicit_action)
    if problems:
        raise ComplianceError("; ".join(problems))
