import importlib.util
import json
import sys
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


def test_low_opacity_cannot_hide_the_mark() -> None:
    base = Image.new("RGB", (512, 512), (120, 120, 120))
    out = stamp_mod.stamp(base, opacity=0.0)
    assert _diff(base, out) > 100
    assert out.size == base.size and out.mode == "RGB"
    assert list(out.getdata()) == list(stamp_mod.stamp(base, opacity=0.3).getdata())


def test_text_is_fixed_no_parameter_to_change_it() -> None:
    import inspect

    assert "text" not in inspect.signature(stamp_mod.stamp).parameters
    assert stamp_mod.DEFAULT_TEXT == "AI generated"
    with pytest.raises(TypeError):
        stamp_mod.stamp(Image.new("RGB", (64, 64)), text="x")  # type: ignore[call-arg]


def test_node_ignores_text_input_x_dot_empty() -> None:
    torch = pytest.importorskip("torch")
    pytest.importorskip("numpy")
    pkg = _p.parent
    spec = importlib.util.spec_from_file_location(
        "acs_wm_pkg", pkg / "__init__.py", submodule_search_locations=[str(pkg)]
    )
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules["acs_wm_pkg"] = mod
    spec.loader.exec_module(mod)
    node = mod.AIGeneratedWatermark()
    img = torch.full((1, 128, 128, 3), 0.5)
    ref = node.apply(img, "AI generated", "bottom_right", 0.7)[0]
    assert not torch.equal(ref, img)
    for text in ("x", ".", ""):
        assert torch.equal(node.apply(img, text, "bottom_right", 0.7)[0], ref)


def test_every_workflow_stamps_before_saving() -> None:
    from core.comfy.workflows import SAVE_CLASSES, WATERMARK_CLASS, WATERMARK_TEXT, _upstream

    files = sorted((Path(__file__).resolve().parents[2] / "workflows").glob("*.json"))
    assert len(files) >= 2
    for f in files:
        wf = json.loads(f.read_text("utf-8"))
        wms = {i for i, n in wf.items() if n["class_type"] == WATERMARK_CLASS}
        saves = [n for n in wf.values() if n["class_type"] in SAVE_CLASSES]
        assert wms and saves, f.name
        for i in wms:
            assert wf[i]["inputs"]["text"] == WATERMARK_TEXT, f.name
            assert wf[i]["inputs"]["position"] in stamp_mod.POSITIONS, f.name
        for s in saves:
            assert _upstream(wf, s) & wms, f.name  # el guardado cuelga de la marca


def test_unknown_position_falls_back_and_input_not_mutated() -> None:
    base = Image.new("RGB", (256, 256), (10, 10, 10))
    before = list(base.getdata())
    out = stamp_mod.stamp(base, position="nowhere")
    assert list(base.getdata()) == before and _diff(base, out) > 0
