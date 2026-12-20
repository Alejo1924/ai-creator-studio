"""El servidor demo aplica las barreras del contrato (sin saltos)."""
import importlib.util
from pathlib import Path

import pytest

SPEC = importlib.util.spec_from_file_location(
    "demo_server", Path(__file__).resolve().parents[1] / "apps" / "panel" / "dev" / "demo_server.py")
demo = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(demo)


def test_fixture_tiene_variedad():
    items = demo.DemoState().pending()["items"]
    assert 4 <= len(items) <= 6
    assert {a["watermark_applied"] for a in items} == {True, False}
    assert any(a["content_rating"] == "adult" for a in items)


def test_sin_watermark_no_se_aprueba():
    s = demo.DemoState()
    with pytest.raises(demo.ApiError) as e:
        s.review("demo-003", "approve", None)
    assert (e.value.status, e.value.code) == (409, "watermark_missing")
    assert s.assets["demo-003"]["review_status"] == "pending"


def test_adult_con_uso_publico_no_se_aprueba():
    s = demo.DemoState()
    with pytest.raises(demo.ApiError) as e:
        s.review("demo-005", "approve", None)
    assert e.value.code == "destination_not_sfw"


def test_reject_exige_notas_y_no_se_revisa_dos_veces():
    s = demo.DemoState()
    with pytest.raises(demo.ApiError) as e:
        s.review("demo-001", "reject", "  ")
    assert e.value.code == "notes_required"
    s.review("demo-001", "approve", None)
    assert s.audit[-1]["action"] == "asset.approved"
    with pytest.raises(demo.ApiError) as e:
        s.review("demo-001", "reject", "x")
    assert e.value.code == "already_reviewed"


def test_no_hay_bandera_para_saltar_controles():
    src = (Path(demo.__file__)).read_text(encoding="utf-8").lower()
    assert "--force" not in src and "bypass" not in src
