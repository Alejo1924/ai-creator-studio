from __future__ import annotations

from typing import Any

import httpx

from core.backends.base import Backend
from core.comfy.client import ComfyClient
from core.compliance.gate import JobRequest


class LocalBackend(Backend):
    """ComfyUI en GPU local propia; puede declararse adult_allowed=True."""

    type = "local"

    def __init__(
        self,
        name: str,
        endpoint: str,
        *,
        adult_allowed: bool = False,
        active: bool = True,
        client: httpx.Client | None = None,
    ) -> None:
        super().__init__(name, endpoint, adult_allowed=adult_allowed, active=active)
        self._client = ComfyClient(endpoint, self, client=client)

    def run_workflow(self, workflow: dict[str, Any], job: JobRequest) -> tuple[Any, list[bytes]]:
        return self._client.run(workflow, job)
