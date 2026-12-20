"""Puertos (interfaces) hacia proveedores externos.

Las implementaciones reales viven en core/comfy, core/storage y core/media
(otros agentes). Aquí solo están los contratos y los mocks usados hasta que
el dueño configure las cuentas (RunPod, R2).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Protocol

WM = b"|AI generated|"  # marca simulada en los mocks


@dataclass
class ComfyOutput:
    data: bytes
    kind: str  # image | video
    width: int | None = None
    height: int | None = None
    duration_s: float | None = None
    watermark_applied: bool = False  # lo marca el workflow ("AI generated")


@dataclass
class RunResult:
    """Resultado de un workflow (contrato 02). cost_usd: costo del job (Serverless), si se conoce."""

    outputs: list[ComfyOutput]
    prompt_id: str | None = None
    cost_usd: float | None = None


class ComfyClient(Protocol):
    def run(self, endpoint: str, workflow_name: str, params: dict[str, Any]) -> RunResult:
        """Envía el workflow (POST /prompt), espera /history y descarga /view."""


class Watermarker(Protocol):
    def apply(self, output: ComfyOutput) -> ComfyOutput:
        """Respaldo ffmpeg: devuelve el output con marca y watermark_applied=True."""

    def has_watermark(self, output: ComfyOutput) -> bool:
        """Verifica la marca "AI generated" en el contenido real (no el flag)."""


class Storage(Protocol):
    """Contrato docs/contracts/03: bucket privado, solo URLs prefirmadas <=300 s."""

    def put(self, key: str, data: bytes, content_type: str) -> None: ...

    def move(self, src_key: str, dst_key: str) -> None: ...

    def presigned_get(self, key: str, expires_s: int = 300) -> str: ...

    def exists(self, key: str) -> bool: ...


# ----------------------------- mocks ---------------------------------------


class MockComfyClient:
    """Mock de la API de ComfyUI. `workflow_watermarks=False` simula un workflow sin marca."""

    def __init__(
        self,
        workflow_watermarks: bool = True,
        fail_times: int = 0,
        spoof_flag: bool = False,
        cost_usd: float | None = None,
    ):
        self.workflow_watermarks = workflow_watermarks
        self.fail_times = fail_times
        self.spoof_flag = spoof_flag  # miente: flag true sin marca real
        self.cost_usd = cost_usd  # simula el costo que reporta RunPod Serverless
        self.calls: list[tuple[str, str, dict[str, Any]]] = []

    def run(self, endpoint: str, workflow_name: str, params: dict[str, Any]) -> RunResult:
        self.calls.append((endpoint, workflow_name, params))
        if self.fail_times > 0:
            self.fail_times -= 1
            raise RuntimeError("mock comfy: fallo simulado")
        out = ComfyOutput(
            data=b"\x89PNG-mock" + (WM if self.workflow_watermarks else b""),
            kind="image",
            width=1024,
            height=1024,
            watermark_applied=self.workflow_watermarks or self.spoof_flag,
        )
        return RunResult([out], prompt_id="mock-prompt", cost_usd=self.cost_usd)


class MockWatermarker:
    def __init__(self, ok: bool = True):
        self.ok = ok

    def apply(self, output: ComfyOutput) -> ComfyOutput:
        if not self.ok:
            raise RuntimeError("mock ffmpeg: fallo simulado")
        output.data += WM
        output.watermark_applied = True
        return output

    def has_watermark(self, output: ComfyOutput) -> bool:
        return output.data.endswith(WM)


class InMemoryStorage:
    def __init__(self) -> None:
        self.objects: dict[str, bytes] = {}

    def put(self, key: str, data: bytes, content_type: str = "application/octet-stream") -> None:
        self.objects[key] = data

    def move(self, src_key: str, dst_key: str) -> None:
        self.objects[dst_key] = self.objects.pop(src_key)

    def presigned_get(self, key: str, expires_s: int = 300) -> str:
        return f"memory://{key}?expires={min(expires_s, 300)}"

    def exists(self, key: str) -> bool:
        return key in self.objects
