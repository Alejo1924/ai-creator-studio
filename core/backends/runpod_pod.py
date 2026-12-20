from __future__ import annotations

import time
from typing import Any

import httpx

from core.backends.base import RunPodBackend
from core.backends.cost import CostSink, JobCost, Rate, compute_cost
from core.comfy.client import ComfyClient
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
        **kw: Any,
    ) -> None:
        """`rate`: USD/hora del pod (p. ej. RTX 4090), configurada por el dueño."""
        super().__init__(name, endpoint, active=active, **kw)
        self._client = ComfyClient(endpoint, self, client=client)
        self.rate = rate or Rate()
        self.cost_sink = cost_sink
        self.last_cost: JobCost | None = None

    def run_workflow(self, workflow: dict[str, Any], job: JobRequest) -> tuple[Any, list[bytes]]:
        start = time.monotonic()
        try:
            return self._client.run(workflow, job)
        finally:
            # El pod factura por tiempo; si el Gate bloqueó (0 POST) el tiempo es ~0.
            self.last_cost = compute_cost(
                self.name, self.type, time.monotonic() - start, self.rate
            )
            if self.cost_sink:
                self.cost_sink(self.last_cost)
