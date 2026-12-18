"""Guardas estáticas de la sección 7: fallan si alguien añade una vía para saltarla.

Se amplían cuando existan core/compliance, workflows reales y la API.
"""
import re
from pathlib import Path

import pytest

from tests.mocks.comfy_mock import FORBIDDEN_NODE_MARKERS

ROOT = Path(__file__).resolve().parents[2]
SKIP_DIRS = {".git", "tests", "node_modules", ".venv"}
BYPASS = re.compile(
    r"(skip|disable|bypass|no)_?(compliance|watermark|review|gate)|compliance_(off|disabled)",
    re.I,
)


def source_files(*suffixes):
    for p in ROOT.rglob("*"):
        rel = set(p.relative_to(ROOT).parts)
        if p.is_file() and p.suffix in suffixes and not (rel & SKIP_DIRS):
            yield p


def test_workflows_sin_face_swap():
    for p in (ROOT / "workflows").rglob("*.json"):
        text = p.read_text().lower()
        for m in FORBIDDEN_NODE_MARKERS:
            assert m not in text, f"{p}: nodo prohibido {m}"


def test_sin_banderas_para_saltar_la_seccion_7():
    for p in source_files(".py", ".yaml", ".yml", ".json", ".toml", ".ps1"):
        assert not BYPASS.search(p.read_text(errors="ignore")), f"posible bypass en {p}"


def test_sin_archivos_de_entorno_versionados():
    prefijo = "." + "env"
    for p in ROOT.rglob("*"):
        if p.is_file() and ".git" not in p.parts:
            if p.name.startswith(prefijo):
                assert p.name.endswith(".example"), f"archivo de entorno versionado: {p}"


def test_blocklist_existe_cuando_hay_compliance():
    cdir = ROOT / "core" / "compliance"
    if not list(cdir.glob("*.py")):
        pytest.skip("core/compliance aún sin código")
    assert (cdir / "blocklist.yaml").exists()
