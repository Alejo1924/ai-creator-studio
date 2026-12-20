"""Backend RunPod simulado: se usa cuando RUNPOD_API_KEY está vacía (no sale a la red)."""
from __future__ import annotations

from typing import Any

from core.backends.base import RunPodBackend
from core.backends.cost import JobCost
from core.comfy.client import enforce_gate
from core.compliance.gate import JobRequest


class MockRunPodBackend(RunPodBackend):
    """Pasa por el mismo Gate y validación de workflow que el real; devuelve bytes falsos."""

    is_mock = True

    def __init__(self, name: str, kind: str = "runpod_pod", **kw: Any) -> None:
        super().__init__(name, "mock://runpod", **kw)
        self.type = kind
        self.calls = 0
        self.last_cost: JobCost | None = None

    def run_workflow(self, workflow: dict[str, Any], job: JobRequest) -> tuple[Any, list[bytes]]:
        enforce_gate(workflow, job, self)
        self.calls += 1
        self.last_cost = JobCost(self.name, self.type, 0.0, 0.0, None, False)
        return {"mock": True}, [b"MOCK_PNG"]
