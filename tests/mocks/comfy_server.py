"""Ruta del mock de ComfyUI según docs/contracts/02 (tests/mocks/comfy_server.py).

La implementación vive en tests/mocks/comfy_mock.py; este módulo es el punto de
importación oficial. Pendiente: mover la implementación aquí y borrar comfy_mock.py
cuando haya terminal con `git mv`.
"""
from tests.mocks.comfy_mock import (
    FORBIDDEN_NODE_MARKERS,
    ComfyMock,
    forbidden_nodes,
    tiny_png,
)

__all__ = ["ComfyMock", "FORBIDDEN_NODE_MARKERS", "forbidden_nodes", "tiny_png"]
