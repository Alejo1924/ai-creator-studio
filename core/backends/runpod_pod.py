from __future__ import annotations

from typing import Any

import httpx

from core.backends.base import RunPodBackend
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
        **kw: Any,
    ) -> None:
        super().__init__(name, endpoint, active=active, **kw)
        self._client = ComfyClient(endpoint, self, client=client)

    def run_workflow(self, workflow: dict[str, Any], job: JobRequest) -> tuple[Any, list[bytes]]:
        return self._client.run(workflow, job)
