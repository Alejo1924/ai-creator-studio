"""Cliente de la API de ComfyUI: POST /prompt, GET /history/{id}, GET /view."""
from __future__ import annotations

import dataclasses
import time
import uuid
from dataclasses import dataclass, field
from typing import Any, Protocol

import httpx

from core.comfy.workflows import WorkflowError, validate_workflow
from core.compliance.gate import JobRequest, evaluate_job
from core.compliance.routing import Backend as GateBackend


class ComfyError(RuntimeError):
    pass


class HasGateBackend(Protocol):
    def to_gate(self) -> GateBackend: ...


def enforce_gate(workflow: dict[str, Any], job: JobRequest, backend: HasGateBackend) -> None:
    """Valida el workflow y evalúa el Compliance Gate; solo pasa si queda 'queued' en este backend."""
    try:
        validate_workflow(workflow)
    except WorkflowError as e:
        raise ComfyError(f"workflow rechazado: {e}") from e
    gate_backend = backend.to_gate()
    decision = evaluate_job(dataclasses.replace(job, workflow=workflow), [gate_backend])
    if not decision.allowed or decision.backend_id != gate_backend.id:
        raise ComfyError(f"Compliance Gate: blocked ({'; '.join(decision.reasons)})")


@dataclass
class ComfyResult:
    prompt_id: str
    images: list[dict[str, str]] = field(default_factory=list)
    outputs: dict[str, Any] = field(default_factory=dict)


class ComfyClient:
    def __init__(
        self,
        base_url: str,
        backend: HasGateBackend,
        *,
        headers: dict[str, str] | None = None,
        client: httpx.Client | None = None,
        poll_interval: float = 1.0,
        timeout: float = 600.0,
    ) -> None:
        self._http = client or httpx.Client(
            base_url=base_url.rstrip("/"), headers=headers, timeout=30.0
        )
        self._backend = backend
        self.poll_interval = poll_interval
        self.timeout = timeout

    def submit(self, workflow: dict[str, Any], job: JobRequest) -> str:
        enforce_gate(workflow, job, self._backend)  # antes de cualquier POST
        r = self._http.post("/prompt", json={"prompt": workflow, "client_id": str(uuid.uuid4())})
        if r.status_code != 200:
            raise ComfyError(f"/prompt falló: {r.status_code} {r.text[:200]}")
        pid = r.json().get("prompt_id")
        if not pid:
            raise ComfyError("/prompt sin prompt_id")
        return str(pid)

    def history(self, prompt_id: str) -> dict[str, Any] | None:
        r = self._http.get(f"/history/{prompt_id}")
        if r.status_code != 200:
            raise ComfyError(f"/history falló: {r.status_code}")
        entry: dict[str, Any] | None = r.json().get(prompt_id)
        return entry

    def wait(self, prompt_id: str) -> ComfyResult:
        deadline = time.monotonic() + self.timeout
        while True:
            entry = self.history(prompt_id)
            if entry:
                status = entry.get("status", {})
                if status.get("status_str") == "error":
                    raise ComfyError(f"ejecución fallida en ComfyUI: {prompt_id}")
                outputs = entry.get("outputs", {})
                images = [img for o in outputs.values() for img in o.get("images", [])]
                if status.get("completed") is True or (
                    status.get("status_str") == "success" and outputs
                ):
                    return ComfyResult(prompt_id, images, outputs)
            if time.monotonic() > deadline:
                raise ComfyError(f"timeout esperando {prompt_id}")
            time.sleep(self.poll_interval)

    def view(self, filename: str, subfolder: str = "", type_: str = "output") -> bytes:
        r = self._http.get(
            "/view", params={"filename": filename, "subfolder": subfolder, "type": type_}
        )
        if r.status_code != 200:
            raise ComfyError(f"/view falló: {r.status_code}")
        return r.content

    def run(self, workflow: dict[str, Any], job: JobRequest) -> tuple[ComfyResult, list[bytes]]:
        res = self.wait(self.submit(workflow, job))
        data = [
            self.view(i["filename"], i.get("subfolder", ""), i.get("type", "output"))
            for i in res.images
        ]
        return res, data
