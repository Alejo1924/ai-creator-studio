import importlib.util
from pathlib import Path

import pytest

pytest.importorskip("PIL")
from PIL import Image

_p = Path(__file__).resolve().parents[2] / "workflows/comfy_nodes/ai_generated_watermark/stamp.py"
_spec = importlib.util.spec_from_file_location("acs_stamp", _p)
assert _spec and _spec.loader
stamp_mod = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(stamp_mod)


def _diff(a: Image.Image, b: Image.Image) -> int:
    return sum(1 for p, q in zip(a.getdata(), b.getdata(), strict=True) if p != q)


def test_stamp_changes_pixels_in_every_position() -> None:
    base = Image.new("RGB", (512, 512), (120, 120, 120))
    for pos in stamp_mod.POSITIONS:
        assert _diff(base, stamp_mod.stamp(base, position=pos)) > 100


def test_empty_text_and_low_opacity_cannot_hide_the_mark() -> None:
    base = Image.new("RGB", (512, 512), (120, 120, 120))
    out = stamp_mod.stamp(base, text="   ", opacity=0.0)
    assert _diff(base, out) > 100
    assert out.size == base.size and out.mode == "RGB"


def test_unknown_position_falls_back_and_input_not_mutated() -> None:
    base = Image.new("RGB", (256, 256), (10, 10, 10))
    before = list(base.getdata())
    out = stamp_mod.stamp(base, position="nowhere")
    assert list(base.getdata()) == before and _diff(base, out) > 0
