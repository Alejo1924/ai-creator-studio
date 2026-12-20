from __future__ import annotations

import time
from typing import Any

import httpx

from core.backends.base import RunPodBackend
from core.backends.cost import (
    CostCapExceeded,
    CostSink,
    JobCost,
    Rate,
    compute_cost,
    max_seconds,
)
from core.comfy.client import ComfyClient, ComfyError
from core.compliance.gate import JobRequest


class RunPodPodBackend(RunPodBackend):
    """ComfyUI en un pod de RunPod (COMFYUI_POD_URL)."""

    type = "runpod_pod"

    def __init__(
        self,
        name: str,
        endpoint: str,
        *,
        active: bool = True,
        client: httpx.Client | None = None,
        rate: Rate | None = None,
        cost_sink: CostSink | None = None,
        max_cost_usd: float | None = None,
        **kw: Any,
    ) -> None:
        """`rate`: USD/hora del pod (p. ej. RTX 4090), configurada por el dueño.
        `max_cost_usd`: tope por job (RUNPOD_MAX_COST_PER_JOB_USD); con tarifa, limita el tiempo."""
        super().__init__(name, endpoint, active=active, **kw)
        self._client = ComfyClient(endpoint, self, client=client)
        self.rate = rate or Rate()
        self.cost_sink = cost_sink
        self.max_cost_usd = max_cost_usd
        self.last_cost: JobCost | None = None
        cap_s = max_seconds(self.rate.usd_per_hour, max_cost_usd)
        if cap_s is not None:
            self._client.timeout = min(self._client.timeout, cap_s)

    def run_workflow(self, workflow: dict[str, Any], job: JobRequest) -> tuple[Any, list[bytes]]:
        start = time.monotonic()
        try:
            try:
                return self._client.run(workflow, job)
            except CostCapExceeded:
                raise
            except ComfyError as e:
                cap_s = max_seconds(self.rate.usd_per_hour, self.max_cost_usd)
                if cap_s is not None and time.monotonic() - start >= cap_s and "timeout" in str(e):
                    raise CostCapExceeded("tope de costo por job superado") from e
                raise
        finally:
            # El pod factura por tiempo; si el Gate bloqueó (0 POST) el tiempo es ~0.
            self.last_cost = compute_cost(
                self.name, self.type, time.monotonic() - start, self.rate
            )
            if self.cost_sink:
                self.cost_sink(self.last_cost)
