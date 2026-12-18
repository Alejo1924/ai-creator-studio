"""Puertos (interfaces) hacia proveedores externos.

Las implementaciones reales viven en core/comfy, core/storage y core/media
(otros agentes). Aquí solo están los contratos y los mocks usados hasta que
el dueño configure las cuentas (RunPod, R2).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Protocol


@dataclass
class ComfyOutput:
    data: bytes
    kind: str  # image | video
    width: int | None = None
    height: int | None = None
    duration_s: float | None = None
    watermark_applied: bool = False  # lo marca el workflow ("AI generated")


class ComfyClient(Protocol):
    def run(self, endpoint: str, workflow_name: str, params: dict[str, Any]) -> list[ComfyOutput]:
        """Envía el workflow (POST /prompt), espera /history y descarga /view."""


class Watermarker(Protocol):
    def apply(self, output: ComfyOutput) -> ComfyOutput:
        """Respaldo ffmpeg: devuelve el output con marca y watermark_applied=True."""


class Storage(Protocol):
    def put(self, key: str, data: bytes) -> None: ...

    def move(self, src_key: str, dst_key: str) -> None: ...

    def presign(self, key: str, expires_s: int = 300) -> str | None:
        """URL prefirmada de lectura (<=300 s) o None si el objeto no es accesible."""


# ----------------------------- mocks ---------------------------------------


class MockComfyClient:
    """Mock de la API de ComfyUI. `workflow_watermarks=False` simula un workflow sin marca."""

    def __init__(self, workflow_watermarks: bool = True, fail_times: int = 0):
        self.workflow_watermarks = workflow_watermarks
        self.fail_times = fail_times
        self.calls: list[tuple[str, str, dict[str, Any]]] = []

    def run(self, endpoint: str, workflow_name: str, params: dict[str, Any]) -> list[ComfyOutput]:
        self.calls.append((endpoint, workflow_name, params))
        if self.fail_times > 0:
            self.fail_times -= 1
            raise RuntimeError("mock comfy: fallo simulado")
        return [
            ComfyOutput(
                data=b"\x89PNG-mock",
                kind="image",
                width=1024,
                height=1024,
                watermark_applied=self.workflow_watermarks,
            )
        ]


class MockWatermarker:
    def __init__(self, ok: bool = True):
        self.ok = ok

    def apply(self, output: ComfyOutput) -> ComfyOutput:
        if not self.ok:
            raise RuntimeError("mock ffmpeg: fallo simulado")
        output.watermark_applied = True
        return output


class InMemoryStorage:
    def __init__(self) -> None:
        self.objects: dict[str, bytes] = {}

    def put(self, key: str, data: bytes) -> None:
        self.objects[key] = data

    def move(self, src_key: str, dst_key: str) -> None:
        self.objects[dst_key] = self.objects.pop(src_key)

    def presign(self, key: str, expires_s: int = 300) -> str | None:
        return f"memory://{key}?expires={min(expires_s, 300)}" if key in self.objects else None
