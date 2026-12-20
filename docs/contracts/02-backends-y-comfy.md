# Contrato: Backends (`core/backends`) y cliente ComfyUI (`core/comfy`)

Dueño: studio-comfy. Consumidor: studio-backend (worker). Todo con mocks hasta que el dueño configure RunPod.

## Backends
```python
# core/backends/base.py
from typing import Protocol
from dataclasses import dataclass

@dataclass(frozen=True)
class BackendConfig:
    id: int; name: str
    type: str            # "runpod_pod" | "runpod_serverless" | "local"
    endpoint: str
    adult_allowed: bool  # runpod_* => SIEMPRE False (validado por core.compliance)
    active: bool

@dataclass(frozen=True)
class RunResult:
    outputs: list["OutputFile"]   # filename, subfolder, bytes_ref
    prompt_id: str
    cost_usd: float | None        # hito 9
    meta: dict                    # modelo, lora, seed efectivos (para audit_log)

class GpuBackend(Protocol):
    config: BackendConfig
    async def health(self) -> bool: ...
    async def run_workflow(self, workflow: dict, *, timeout_s: int) -> RunResult: ...
```
- Fábrica: `get_backend(config: BackendConfig) -> GpuBackend`. Registrar un backend pasa por `core.compliance.assert_backend_registration`.
- Errores: `BackendUnavailable` (reintentable), `WorkflowRejected` (no reintentable), `BackendTimeout`.

## Cliente ComfyUI
```python
# core/comfy/client.py
class ComfyClient:
    def __init__(self, base_url: str, http: httpx.AsyncClient | None = None): ...
    async def submit(self, workflow: dict) -> str                     # POST /prompt -> prompt_id
    async def wait(self, prompt_id: str, timeout_s: int) -> dict      # polling GET /history/{id}
    async def fetch(self, filename: str, subfolder: str, type_: str) -> bytes  # GET /view

# core/comfy/workflows.py
def load_workflow(name: str, params: dict) -> dict
```
- `load_workflow` lee `workflows/<name>.json` (API Format) y sustituye solo parámetros declarados (`prompt`, `negative`, `seed`, `lora_name`, `width`, `height`, `init_image`). Rechaza nodos de face swap (`forbidden_nodes`) y exige el nodo de watermark "AI generated" en workflows de salida final.
- Nunca se construye un workflow a mano en código.
- Mock de ComfyUI para tests: `tests/mocks/comfy_server.py` (studio-qa) con `/prompt`, `/history`, `/view`.
