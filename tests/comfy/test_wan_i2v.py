import pytest

from core.comfy import ComfyError, WorkflowError, load_workflow
from core.comfy.motion import build_i2v_workflow, load_motion_templates


def test_templates_in_range() -> None:
    t = load_motion_templates()
    assert t and all(49 <= int(v["length"]) <= 81 for v in t.values())


def test_build_i2v() -> None:
    wf = build_i2v_workflow("gentle_breeze", "img_001.png", 5)
    assert wf["5"]["inputs"]["image"] == "img_001.png"
    assert wf["10"]["inputs"]["seed"] == 5
    assert wf["9"]["inputs"]["length"] == 65
    classes = {n["class_type"] for n in wf.values()}
    assert "AIGeneratedWatermark" in classes and "SaveVideo" in classes


def test_unknown_template() -> None:
    with pytest.raises(WorkflowError):
        build_i2v_workflow("nope", "x.png", 1)


def test_i2v_watermark_bypass_rejected() -> None:
    from core.comfy import ComfyClient

    wf = load_workflow("video_wan_i2v_v1")
    wf["13"]["inputs"]["images"] = ["11", 0]  # CreateVideo sin watermark
    with pytest.raises(ComfyError):
        ComfyClient("http://c").submit(wf)
