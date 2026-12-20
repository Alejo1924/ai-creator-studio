from __future__ import annotations

import base64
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
from core.comfy.client import ComfyError, enforce_gate
from core.compliance.gate import JobRequest


class RunPodServerlessBackend(RunPodBackend):
    """Endpoint serverless (worker-comfyui): POST /run, GET /status/{id}."""

    type = "runpod_serverless"

    def __init__(
        self,
        name: str,
        endpoint: str,
        *,
        api_key: str = "",
        active: bool = True,
        client: httpx.Client | None = None,
        poll_interval: float = 2.0,
        timeout: float = 600.0,
        rate: Rate | None = None,
        cost_sink: CostSink | None = None,
        max_cost_usd: float | None = None,
        **kw: Any,
    ) -> None:
        """`rate`: USD/hora equivalente del worker (USD/s * 3600), configurada por el dueño.
        `max_cost_usd`: tope por job; si la estimación lo supera se cancela y se lanza error."""
        super().__init__(name, endpoint, active=active, **kw)
        self.max_cost_usd = max_cost_usd
        self.rate = rate or Rate()
        self.cost_sink = cost_sink
        self.last_cost: JobCost | None = None
        # La api_key solo vive en los headers del cliente httpx; no se guarda como atributo.
        headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
        self._http = client or httpx.Client(
            base_url=endpoint.rstrip("/"), headers=headers, timeout=30.0
        )
        self.poll_interval = poll_interval
        self.timeout = timeout

    def __repr__(self) -> str:
        return f"RunPodServerlessBackend(name={self.name!r}, endpoint={self.endpoint!r})"

    def run_workflow(self, workflow: dict[str, Any], job: JobRequest) -> tuple[Any, list[bytes]]:
        enforce_gate(workflow, job, self)  # antes de cualquier POST
        r = self._http.post("/run", json={"input": {"workflow": workflow}})
        if r.status_code != 200:
            raise ComfyError(f"/run falló: {r.status_code} {r.text[:200]}")
        job_id = r.json()["id"]
        deadline = time.monotonic() + self.timeout
        while True:
            s = self._http.get(f"/status/{job_id}")
            if s.status_code != 200:
                raise ComfyError(f"/status falló: {s.status_code}")
            body = s.json()
            st = body.get("status")
            if st == "COMPLETED":
                imgs = body.get("output", {}).get("images", [])
                # executionTime (ms) lo informa RunPod en /status; sin él, tiempo medido.
                ms = body.get("executionTime")
                secs = ms / 1000.0 if isinstance(ms, (int, float)) else (
                    time.monotonic() - (deadline - self.timeout)
                )
                self.last_cost = compute_cost(self.name, self.type, secs, self.rate)
                if self.cost_sink:
                    self.cost_sink(self.last_cost)
                return body, [base64.b64decode(i["data"]) for i in imgs]
            if st in ("FAILED", "CANCELLED", "TIMED_OUT"):
                raise ComfyError(f"serverless {st}: {job_id}")
            cap_s = max_seconds(self.rate.usd_per_hour, self.max_cost_usd)
            elapsed = time.monotonic() - (deadline - self.timeout)
            if cap_s is not None and elapsed >= cap_s:
                self._http.post(f"/cancel/{job_id}")
                self.last_cost = compute_cost(self.name, self.type, elapsed, self.rate)
                if self.cost_sink:
                    self.cost_sink(self.last_cost)
                raise CostCapExceeded(f"tope de costo por job superado: {job_id}")
            if time.monotonic() > deadline:
                raise ComfyError(f"timeout esperando {job_id}")
            time.sleep(self.poll_interval)
