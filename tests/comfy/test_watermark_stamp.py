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


@pytest.mark.parametrize("text", ["x", ".", "Hola", "AI", "generated"])
def test_text_without_ai_generated_uses_default(text: str) -> None:
    base = Image.new("RGB", (512, 512), (120, 120, 120))
    assert list(stamp_mod.stamp(base, text=text).getdata()) == list(
        stamp_mod.stamp(base, text=stamp_mod.DEFAULT_TEXT).getdata())


def test_text_containing_ai_generated_is_kept() -> None:
    base = Image.new("RGB", (512, 512), (120, 120, 120))
    custom = stamp_mod.stamp(base, text="AI generated · demo")
    assert list(custom.getdata()) != list(stamp_mod.stamp(base).getdata())


def test_workflows_use_the_watermark_node() -> None:
    import json
    wf_dir = Path(__file__).resolve().parents[2] / "workflows"
    for name in ("image_sfw_v1.json", "video_wan_i2v_v1.json"):
        nodes = json.loads((wf_dir / name).read_text()).values()
        assert any(isinstance(n, dict) and n.get("class_type") == "AIGeneratedWatermark"
                   for n in nodes), name


def test_node_class_applies_to_a_batch() -> None:
    torch = pytest.importorskip("torch")
    pytest.importorskip("numpy")
    import sys
    pkg = _p.parent
    sys.path.insert(0, str(pkg.parent))
    try:
        mod = importlib.import_module("ai_generated_watermark")
    finally:
        sys.path.remove(str(pkg.parent))
    node = mod.AIGeneratedWatermark()
    batch = torch.full((2, 128, 128, 3), 0.4)
    (out,) = node.apply(batch, "x", "bottom_right", 0.0)
    assert out.shape == batch.shape and not torch.equal(out, batch)


def test_unknown_position_falls_back_and_input_not_mutated() -> None:
    base = Image.new("RGB", (256, 256), (10, 10, 10))
    before = list(base.getdata())
    out = stamp_mod.stamp(base, position="nowhere")
    assert list(base.getdata()) == before and _diff(base, out) > 0
