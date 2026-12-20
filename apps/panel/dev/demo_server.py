"""Servidor DEMO local del panel (MH-215). Solo para capturas; NO es la API real.

- Escucha solo en 127.0.0.1, sin autenticación real (no hay sesión: revisor fijo "demo").
- Datos de demo_assets.json en memoria; nada se guarda ni se publica.
- Aplica las mismas barreras del contrato 04-api-panel: sin watermark_applied=true no se aprueba
  (409 watermark_missing), adult con uso público tampoco (409 destination_not_sfw), rechazar exige notas.
- No existe bandera ni parámetro para saltarlas.
"""
import argparse
import json
import re
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

HERE = Path(__file__).resolve().parent
STATIC = HERE.parent / "static"
PUBLIC_USES = {"profile_photo", "banner", "fanvue_intro", "instagram", "tiktok"}
REVIEWER = "demo"


class ApiError(Exception):
    def __init__(self, status: int, code: str, message: str):
        super().__init__(message)
        self.status, self.code, self.message = status, code, message


class DemoState:
    def __init__(self, assets: list[dict] | None = None):
        if assets is None:
            assets = json.loads((HERE / "demo_assets.json").read_text(encoding="utf-8"))
        self.assets = {a["id"]: {**a, "review_status": "pending", "reviewer": None, "notes": None}
                       for a in assets}
        self.audit: list[dict] = []

    def public(self, a: dict) -> dict:
        out = {k: v for k, v in a.items() if k != "hue"}
        out["preview_url"] = f"/demo/preview/{a['id']}.svg"
        return out

    def pending(self) -> dict:
        items = [self.public(a) for a in self.assets.values() if a["review_status"] == "pending"]
        return {"items": items, "next_cursor": None}

    def get(self, asset_id: str) -> dict:
        a = self.assets.get(asset_id)
        if a is None:
            raise ApiError(404, "not_found", "Asset no encontrado")
        return a

    def review(self, asset_id: str, decision: str, notes: str | None) -> dict:
        a = self.get(asset_id)
        notes = (notes or "").strip()
        if a["review_status"] != "pending":
            raise ApiError(409, "already_reviewed", "El asset ya fue revisado")
        if decision == "approve":
            if a["watermark_applied"] is not True:
                raise ApiError(409, "watermark_missing", "watermark_applied debe ser true")
            if a["content_rating"] != "sfw" and a["intended_use"] in PUBLIC_USES:
                raise ApiError(409, "destination_not_sfw", "Uso público exige content_rating sfw")
        elif not notes:
            raise ApiError(422, "notes_required", "Las notas son obligatorias al rechazar")
        a["review_status"] = "approved" if decision == "approve" else "rejected"
        a["reviewer"], a["notes"] = REVIEWER, notes or None
        self.audit.append({"entity": "asset", "entity_id": asset_id, "action": f"asset.{a['review_status']}",
                           "actor": REVIEWER})
        return self.public(a)


def preview_svg(a: dict) -> bytes:
    h = a.get("hue", 200)
    svg = (f'<svg xmlns="http://www.w3.org/2000/svg" width="{a["width"]}" height="{a["height"]}" '
           f'viewBox="0 0 {a["width"]} {a["height"]}"><defs><linearGradient id="g" x1="0" y1="0" x2="1" y2="1">'
           f'<stop offset="0" stop-color="hsl({h},45%,35%)"/><stop offset="1" stop-color="hsl({h},45%,15%)"/>'
           f'</linearGradient></defs><rect width="100%" height="100%" fill="url(#g)"/>'
           f'<text x="50%" y="50%" fill="#fff" fill-opacity=".7" font-family="sans-serif" font-size="{a["width"] // 14}" '
           f'text-anchor="middle">DEMO {a["id"]}</text></svg>')
    return svg.encode()


MIME = {".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8",
        ".css": "text/css; charset=utf-8"}


def make_handler(state: DemoState):
    class Handler(BaseHTTPRequestHandler):
        def _send(self, status: int, body: bytes, ctype: str):
            self.send_response(status)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def _json(self, status: int, obj: dict):
            self._send(status, json.dumps(obj).encode(), "application/json")

        def _guard(self, fn):
            try:
                self._json(200, fn())
            except ApiError as e:
                self._json(e.status, {"error": {"code": e.code, "message": e.message}})

        def do_GET(self):
            path = self.path.split("?")[0]
            if path == "/health":
                return self._json(200, {"status": "ok", "mode": "demo"})
            if path == "/api/assets":
                return self._guard(state.pending)
            m = re.fullmatch(r"/api/assets/([\w-]+)", path)
            if m:
                return self._guard(lambda: state.public(state.get(m.group(1))))
            m = re.fullmatch(r"/demo/preview/([\w-]+)\.svg", path)
            if m and m.group(1) in state.assets:
                return self._send(200, preview_svg(state.assets[m.group(1)]), "image/svg+xml")
            name = "index.html" if path in ("/", "") else path.lstrip("/")
            f = (STATIC / name).resolve()
            if f.parent == STATIC.resolve() and f.is_file() and f.suffix in MIME:
                return self._send(200, f.read_bytes(), MIME[f.suffix])
            self._json(404, {"error": {"code": "not_found", "message": "No encontrado"}})

        def do_POST(self):
            m = re.fullmatch(r"/api/assets/([\w-]+)/(approve|reject)", self.path.split("?")[0])
            if not m:
                return self._json(404, {"error": {"code": "not_found", "message": "No encontrado"}})
            try:
                raw = self.rfile.read(int(self.headers.get("Content-Length") or 0))
                notes = json.loads(raw or b"{}").get("notes")
            except (ValueError, AttributeError):
                notes = None
            self._guard(lambda: state.review(m.group(1), m.group(2), notes))

        def log_message(self, fmt, *args):
            print("[demo]", fmt % args)

    return Handler


def main() -> None:
    p = argparse.ArgumentParser(description="Panel de aprobación en modo demo local (solo 127.0.0.1)")
    p.add_argument("--port", type=int, default=8765)
    args = p.parse_args()
    srv = ThreadingHTTPServer(("127.0.0.1", args.port), make_handler(DemoState()))
    print(f"DEMO del panel en http://127.0.0.1:{args.port}/  (sin autenticación real; Ctrl+C para salir)")
    srv.serve_forever()


if __name__ == "__main__":
    main()
