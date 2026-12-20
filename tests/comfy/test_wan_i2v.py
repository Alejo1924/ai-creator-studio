from typing import Any

import httpx
import pytest

from core.backends import RunPodPodBackend
from core.comfy import ComfyError, WorkflowError
from core.comfy.motion import build_i2v_workflow, finalize_video, load_motion_templates
from core.comfy.workflows import approved_inputs
from core.compliance.gate import JobRequest
from core.media._ffmpeg import MediaError

JOB = JobRequest("sfw", "a woman walking in a city", apparent_age_min=25)


def _backend(calls: list[str]) -> RunPodPodBackend:
    def h(req: httpx.Request) -> httpx.Response:
        calls.append(req.url.path)
        return httpx.Response(200, json={"prompt_id": "p1"})

    c = httpx.Client(transport=httpx.MockTransport(h), base_url="http://c")
    return RunPodPodBackend("pod", "http://c", client=c)


def test_templates_in_range() -> None:
    t = load_motion_templates()
    assert t and all(49 <= int(v["length"]) <= 81 for v in t.values())


def test_build_and_submit_with_approved_asset() -> None:
    wf = build_i2v_workflow("gentle_breeze", "img_001.png", 5)
    assert wf["5"]["inputs"]["image"] == "img_001.png"
    assert wf["10"]["inputs"]["seed"] == 5 and wf["9"]["inputs"]["length"] == 65
    calls: list[str] = []
    b = _backend(calls)
    with approved_inputs(["img_001.png"]):
        b._client.submit(wf, JOB)
    assert calls == ["/prompt"]


@pytest.mark.parametrize("name", ["../x.png", "a/b.png", "A.png", "x.jpg", "x.png.exe", "", "a\\b.png"])
def test_bad_input_name_rejected(name: str) -> None:
    with pytest.raises(WorkflowError):
        build_i2v_workflow("gentle_breeze", name, 1)


def test_unapproved_asset_zero_post() -> None:
    wf = build_i2v_workflow("gentle_breeze", "ajena_001.png", 5)
    calls: list[str] = []
    b = _backend(calls)
    with pytest.raises(ComfyError):  # sin approved_inputs
        b._client.submit(wf, JOB)
    with approved_inputs(["otra.png"]), pytest.raises(ComfyError):
        b._client.submit(wf, JOB)
    assert calls == []


def test_unknown_template() -> None:
    with pytest.raises(WorkflowError):
        build_i2v_workflow("nope", "x.png", 1)


def test_watermark_bypass_rejected() -> None:
    wf: dict[str, Any] = build_i2v_workflow("gentle_breeze", "img_001.png", 5)
    wf["13"]["inputs"]["images"] = ["11", 0]
    calls: list[str] = []
    with approved_inputs(["img_001.png"]), pytest.raises(ComfyError):
        _backend(calls)._client.submit(wf, JOB)
    assert calls == []


def test_video_without_watermark_output_not_applied(tmp_path: Any) -> None:
    with pytest.raises(MediaError):  # no hay salida con watermark → no puede aprobarse
        finalize_video(tmp_path / "no_existe.mp4", tmp_path / "out.mp4")
