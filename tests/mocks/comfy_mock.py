"""Mock del servidor ComfyUI (POST /prompt, GET /history/{id}, GET /view).

Solo stdlib. Uso en tests:

    with ComfyMock() as mock:
        url = mock.url   # http://127.0.0.1:<puerto>

Simula: cola, polling (history vacío hasta `polls_until_done` consultas), fallos
(`fail_next`) y rechazo de workflows con nodos de face swap (requisito 2, sección 7).
"""
from __future__ import annotations

import json
import struct
import threading
import uuid
import zlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Self
from urllib.parse import parse_qs, urlparse

# Nodos que el mock rechaza: face swap con imágenes de terceros está prohibido.
FORBIDDEN_NODE_MARKERS = (
    "reactor", "faceswap", "face_swap", "roop", "insightface", "ipadapterfaceid",
)


def tiny_png(width: int = 2, height: int = 2) -> bytes:
    """PNG válido mínimo (gris), sin dependencias."""

    def chunk(tag: bytes, data: bytes) -> bytes:
        body = tag + data
        crc = zlib.crc32(body) & 0xFFFFFFFF
        return struct.pack(">I", len(data)) + body + struct.pack(">I", crc)

    raw = b"".join(b"\x00" + b"\x80" * width for _ in range(height))
    ihdr = struct.pack(">IIBBBBB", width, height, 8, 0, 0, 0, 0)
    sig = b"\x89PNG\r\n\x1a\n"
    return sig + chunk(b"IHDR", ihdr) + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b"")


def forbidden_nodes(workflow: dict[str, Any]) -> list[str]:
    found = []
    for node in workflow.values():
        if isinstance(node, dict):
            ctype = str(node.get("class_type", ""))
            if any(m in ctype.lower() for m in FORBIDDEN_NODE_MARKERS):
                found.append(ctype)
    return found


class ComfyMock:
    def __init__(self, polls_until_done: int = 2, filename: str = "ComfyUI_00001_.png") -> None:
        self.polls_until_done = polls_until_done
        self.filename = filename
        self.fail_next = False  # el próximo /prompt devuelve 500
        self.prompts: dict[str, dict[str, Any]] = {}
        self.polls: dict[str, int] = {}
        self.requests: list[tuple[str, str]] = []
        self._server: ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None

    def __enter__(self) -> Self:
        mock = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *a: Any) -> None:
                pass

            def _send(self, code: int, body: bytes, ctype: str = "application/json") -> None:
                self.send_response(code)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def _json(self, code: int, obj: Any) -> None:
                self._send(code, json.dumps(obj).encode())

            def do_POST(self) -> None:
                mock.requests.append(("POST", self.path))
                if urlparse(self.path).path != "/prompt":
                    return self._json(404, {"error": "not found"})
                length = int(self.headers.get("Content-Length", 0))
                try:
                    payload = json.loads(self.rfile.read(length) or b"{}")
                    workflow = payload["prompt"]
                except (ValueError, KeyError):
                    return self._json(400, {"error": {"type": "invalid_prompt"}, "node_errors": {}})
                if mock.fail_next:
                    mock.fail_next = False
                    return self._json(500, {"error": "mock failure"})
                bad = forbidden_nodes(workflow)
                if bad:
                    err = {"type": "forbidden_node", "nodes": bad}
                    return self._json(400, {"error": err, "node_errors": {}})
                pid = str(uuid.uuid4())
                mock.prompts[pid] = workflow
                mock.polls[pid] = 0
                self._json(200, {"prompt_id": pid, "number": len(mock.prompts), "node_errors": {}})

            def do_GET(self) -> None:
                mock.requests.append(("GET", self.path))
                url = urlparse(self.path)
                if url.path.startswith("/history/"):
                    pid = url.path.rsplit("/", 1)[1]
                    if pid not in mock.prompts:
                        return self._json(200, {})
                    mock.polls[pid] += 1
                    if mock.polls[pid] < mock.polls_until_done:
                        return self._json(200, {})
                    img = {"filename": mock.filename, "subfolder": "", "type": "output"}
                    entry = {
                        "prompt": [1, pid, mock.prompts[pid], {}, []],
                        "outputs": {"9": {"images": [img]}},
                        "status": {"status_str": "success", "completed": True, "messages": []},
                    }
                    return self._json(200, {pid: entry})
                if url.path == "/view":
                    q = parse_qs(url.query)
                    if q.get("filename", [""])[0] != mock.filename:
                        return self._json(404, {"error": "file not found"})
                    return self._send(200, tiny_png(), "image/png")
                if url.path == "/system_stats":
                    return self._json(200, {"system": {"comfyui_version": "mock"}, "devices": []})
                self._json(404, {"error": "not found"})

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)
        self._thread.start()
        return self

    def __exit__(self, *exc: object) -> None:
        if self._server:
            self._server.shutdown()
            self._server.server_close()

    @property
    def url(self) -> str:
        assert self._server is not None
        return f"http://127.0.0.1:{self._server.server_address[1]}"
