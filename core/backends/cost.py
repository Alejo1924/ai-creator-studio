"""Costo por job de los backends RunPod.

Las tarifas NO están codificadas: las configura el dueño (USD/hora del pod, USD/s del
endpoint serverless) y se marcan `verified=True` solo cuando las confirma contra la
página de precios de RunPod. Sin tarifa, el costo es None (no se inventa).
"""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from core.comfy.client import ComfyError


@dataclass(frozen=True)
class JobCost:
    backend: str
    backend_type: str
    seconds: float
    usd: float | None
    rate_usd_per_hour: float | None
    rate_verified: bool

    def as_audit(self) -> dict[str, object]:
        """Datos para audit_log / columna de costo (solo inserción)."""
        return {
            "backend": self.backend,
            "backend_type": self.backend_type,
            "seconds": round(self.seconds, 3),
            "cost_usd": None if self.usd is None else round(self.usd, 6),
            "rate_usd_per_hour": self.rate_usd_per_hour,
            "rate_verified": self.rate_verified,
        }


CostSink = Callable[[JobCost], None]


class CostCapExceeded(ComfyError):
    """El costo estimado del job superó RUNPOD_MAX_COST_PER_JOB_USD."""


def max_seconds(usd_per_hour: float | None, cap_usd: float | None) -> float | None:
    """Segundos máximos antes de alcanzar el tope; None si no hay tarifa o tope (no se puede
    estimar: el tope por job no aplica y queda solo el timeout)."""
    if usd_per_hour is None or cap_usd is None or usd_per_hour <= 0:
        return None
    return cap_usd / usd_per_hour * 3600.0


@dataclass(frozen=True)
class Rate:
    """Tarifa en USD por hora (para serverless, USD/s * 3600)."""

    usd_per_hour: float | None = None
    verified: bool = False

    def __post_init__(self) -> None:
        if self.usd_per_hour is not None and self.usd_per_hour < 0:
            raise ValueError("la tarifa no puede ser negativa")


def compute_cost(backend: str, backend_type: str, seconds: float, rate: Rate) -> JobCost:
    seconds = max(0.0, float(seconds))
    usd = None if rate.usd_per_hour is None else seconds / 3600.0 * rate.usd_per_hour
    return JobCost(backend, backend_type, seconds, usd, rate.usd_per_hour, rate.verified)
