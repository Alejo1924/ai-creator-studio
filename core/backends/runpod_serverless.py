from __future__ import annotations

import base64
import time
from typing import Any

import httpx

from core.backends.base import RunPodBackend
from core.comfy.client import ComfyError
from core.comfy.workflows import WorkflowError, validate_workflow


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
        **kw: Any,
    ) -> None:
        super().__init__(name, endpoint, active=active, **kw)
        # La api_key solo vive en los headers del cliente httpx; no se guarda como atributo.
        headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
        self._http = client or httpx.Client(
            base_url=endpoint.rstrip("/"), headers=headers, timeout=30.0
        )
        self.poll_interval = poll_interval
        self.timeout = timeout

    def __repr__(self) -> str:
        return f"RunPodServerlessBackend(name={self.name!r}, endpoint={self.endpoint!r})"

    def run_workflow(self, workflow: dict[str, Any]) -> tuple[Any, list[bytes]]:
        try:
            validate_workflow(workflow)
        except WorkflowError as e:
            raise ComfyError(f"workflow rechazado: {e}") from e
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
                return body, [base64.b64decode(i["data"]) for i in imgs]
            if st in ("FAILED", "CANCELLED", "TIMED_OUT"):
                raise ComfyError(f"serverless {st}: {job_id}")
            if time.monotonic() > deadline:
                raise ComfyError(f"timeout esperando {job_id}")
            time.sleep(self.poll_interval)
