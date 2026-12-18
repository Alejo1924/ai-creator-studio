"""Ejecuta las pruebas JS de panel-logic.js con el runner nativo de Node."""
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.skipif(shutil.which("node") is None, reason="node no disponible")
def test_panel_logic_js():
    r = subprocess.run(
        ["node", "--test", str(ROOT / "tests" / "panel" / "panel-logic.test.js")],
        capture_output=True, text=True, timeout=60, check=False,
    )
    assert r.returncode == 0, r.stdout + r.stderr
