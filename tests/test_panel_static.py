"""Comprobaciones estáticas del panel (sin navegador)."""
import re
from pathlib import Path

STATIC = Path(__file__).resolve().parents[1] / "apps" / "panel" / "static"


def read(name: str) -> str:
    return (STATIC / name).read_text(encoding="utf-8")


def test_css_no_oculta_contenido_en_base():
    css = re.sub(r"/\*.*?\*/", "", read("panel.css"), flags=re.DOTALL)
    assert "opacity: 0;" not in css and "opacity:0;" not in css


def test_css_respeta_reduced_motion_y_solo_props_baratas():
    css = read("panel.css")
    assert "prefers-reduced-motion: reduce" in css
    for prop in ("top", "left", "width", "height", "margin"):
        assert not re.search(rf"transition:[^;]*\b{prop}\b", css)


def test_aprobar_empieza_deshabilitado_y_no_hay_bypass():
    html = read("index.html")
    assert re.search(r'id="approve"[^>]*\bdisabled\b', html)
    logic = read("panel-logic.js")
    assert "watermark_applied !== true" in logic
    js = read("panel.js")
    # la decisión siempre pasa por approveBlockers
    assert "L.approveBlockers" in js
    assert not re.search(r"skip|bypass|force", logic + js, re.IGNORECASE)


def test_panel_servido_sin_mock():
    for name in ("panel.js", "panel-logic.js", "index.html"):
        text = read(name)
        assert "USE_MOCK" not in text and "MOCK" not in text, name
    assert "/approve" in read("panel.js") or '"/" + decision' in read("panel.js")


def test_js_no_inyecta_html():
    assert "innerHTML" not in read("panel.js")
