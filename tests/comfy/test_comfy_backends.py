import base64
import json
from typing import Any

import httpx
import pytest

from core.backends import LocalBackend, RunPodPodBackend, RunPodServerlessBackend
from core.comfy import ComfyClient, ComfyError, WorkflowError, load_workflow
from core.compliance.gate import JobRequest
from core.compliance.routing import select_backend

SFW = JobRequest("sfw", "a woman reading a book in a cafe", apparent_age_min=25)
ADULT = JobRequest("adult", "a woman reading a book in a cafe", apparent_age_min=25)


def mock_comfy(calls: list[str] | None = None) -> httpx.Client:
    def h(req: httpx.Request) -> httpx.Response:
        if calls is not None:
            calls.append(req.url.path)
        if req.url.path == "/prompt":
            return httpx.Response(200, json={"prompt_id": "p1"})
        if req.url.path == "/history/p1":
            img = {"filename": "a.png", "subfolder": "", "type": "output"}
            return httpx.Response(
                200,
                json={"p1": {"status": {"completed": True}, "outputs": {"9": {"images": [img]}}}},
            )
        if req.url.path == "/view":
            return httpx.Response(200, content=b"PNG")
        return httpx.Response(404)

    return httpx.Client(transport=httpx.MockTransport(h), base_url="http://c")


def wf() -> dict[str, Any]:
    return load_workflow("image_sfw_v1")


def test_load_workflow_params() -> None:
    w = load_workflow(
        "image_sfw_v1", {"Positive": {"text": "a woman reading"}, "Sampler": {"seed": 7}}
    )
    assert w["3"]["inputs"]["text"] == "a woman reading"
    assert w["6"]["inputs"]["seed"] == 7


def test_workflow_rejects_faceswap_missing_watermark_and_traversal(tmp_path: Any) -> None:
    (tmp_path / "bad.json").write_text(
        json.dumps({"1": {"class_type": "ReActorFaceSwap", "inputs": {}}})
    )
    (tmp_path / "nowm.json").write_text(
        json.dumps({"1": {"class_type": "SaveImage", "inputs": {}}})
    )
    for name in ("bad", "nowm"):
        with pytest.raises(WorkflowError):
            load_workflow(name, directory=tmp_path)
    with pytest.raises(WorkflowError):
        load_workflow("../x")


def test_client_run_and_gate_order() -> None:
    calls: list[str] = []
    b = RunPodPodBackend("pod", "http://c")
    c = ComfyClient("http://c", b, client=mock_comfy(calls), poll_interval=0)
    res, data = c.run(wf(), SFW)
    assert res.prompt_id == "p1" and data == [b"PNG"]
    assert calls == ["/prompt", "/history/p1", "/view"]


def test_pod_and_local_run() -> None:
    assert RunPodPodBackend("pod", "http://c", client=mock_comfy()).run_workflow(wf(), SFW)[1] == [
        b"PNG"
    ]
    assert LocalBackend("loc", "http://c", client=mock_comfy()).run_workflow(wf(), SFW)[1] == [
        b"PNG"
    ]


def test_serverless_run() -> None:
    def h(req: httpx.Request) -> httpx.Response:
        if req.url.path == "/run":
            return httpx.Response(200, json={"id": "j"})
        out = {"images": [{"data": base64.b64encode(b"X").decode()}]}
        return httpx.Response(200, json={"status": "COMPLETED", "output": out})

    c = httpx.Client(transport=httpx.MockTransport(h), base_url="http://s")
    b = RunPodServerlessBackend("sl", "http://s", client=c, poll_interval=0)
    assert b.run_workflow(wf(), SFW)[1] == [b"X"]


def test_runpod_always_adult_false() -> None:
    with pytest.raises(ValueError):
        RunPodPodBackend("p", "http://x", adult_allowed=True)
    b = RunPodServerlessBackend("s", "http://x")
    assert b.adult_allowed is False
    with pytest.raises(ValueError):
        b.adult_allowed = True


def test_adult_job_blocked_on_runpod_and_allowed_on_local() -> None:
    calls: list[str] = []
    pod = RunPodPodBackend("pod", "http://c", client=mock_comfy(calls))
    with pytest.raises(ComfyError):
        pod.run_workflow(wf(), ADULT)
    assert calls == []
    local = LocalBackend("loc", "http://c", adult_allowed=True, client=mock_comfy(calls))
    assert local.run_workflow(wf(), ADULT)[1] == [b"PNG"]
    local.active = False
    with pytest.raises(ComfyError):
        local.run_workflow(wf(), ADULT)


def test_routing_uses_compliance_select_backend() -> None:
    pod = RunPodPodBackend("pod", "http://x").to_gate()
    local = LocalBackend("loc", "http://y", adult_allowed=True).to_gate()
    assert select_backend("sfw", [pod, local]) == pod
    assert select_backend("adult", [pod, local]) == local
    assert select_backend("adult", [pod]) is None


def test_gate_blocks_minor_prompt_without_http() -> None:
    calls: list[str] = []
    bad = JobRequest("sfw", "a child playing", apparent_age_min=25)
    b = RunPodPodBackend("pod", "http://c", client=mock_comfy(calls))
    with pytest.raises(ComfyError):
        b.run_workflow(wf(), bad)
    with pytest.raises(ComfyError):
        b.run_workflow(wf(), JobRequest("sfw", "portrait", apparent_age_min=20))
    assert calls == []


def test_submit_rejects_faceswap_without_http() -> None:
    w = wf()
    w["20"] = {"class_type": "ReActorFaceSwap", "inputs": {}}
    calls: list[str] = []
    b = RunPodPodBackend("pod", "http://c", client=mock_comfy(calls))
    with pytest.raises(ComfyError):
        b.run_workflow(w, SFW)
    sl = RunPodServerlessBackend("s", "http://c", client=mock_comfy(calls))
    with pytest.raises(ComfyError):
        sl.run_workflow(w, SFW)
    assert calls == []


@pytest.mark.parametrize(
    "mutate",
    [
        lambda w: w["9"]["inputs"].update(images=["7", 0]),  # guardado sin watermark
        lambda w: w["8"]["inputs"].update(opacity=0),
        lambda w: w["8"]["inputs"].update(opacity=0.1),
        lambda w: w["8"]["inputs"].update(position="offscreen"),
        lambda w: w["8"]["inputs"].update(text=""),
        lambda w: w.update({"30": {"class_type": "PreviewImage", "inputs": {"images": ["7", 0]}}}),
        lambda w: w.update(
            {"31": {"class_type": "SaveImageWebsocket", "inputs": {"images": ["7", 0]}}}
        ),
        lambda w: w.update({"32": {"class_type": "IPAdapterApply", "inputs": {}}}),
        lambda w: w.update(
            {"33": {"class_type": "LoadImage", "inputs": {"image": "foto_de_tercero.png"}}}
        ),
        lambda w: w.update({"34": {"class_type": "WanImageToVideo", "inputs": {}}}),
        lambda w: w.update({"35": {"class_type": "CLIPVisionEncode", "inputs": {}}}),
    ],
)
def test_invalid_watermark_or_nodes_rejected_without_http(mutate: Any) -> None:
    w = wf()
    mutate(w)
    calls: list[str] = []
    b = RunPodPodBackend("pod", "http://c", client=mock_comfy(calls))
    with pytest.raises(ComfyError):
        b.run_workflow(w, SFW)
    assert calls == []


def test_params_on_watermark_rejected() -> None:
    with pytest.raises(WorkflowError):
        load_workflow("image_sfw_v1", {"Watermark": {"text": ""}})


def test_wait_requires_completed() -> None:
    def h(req: httpx.Request) -> httpx.Response:
        body = {
            "p1": {"status": {"completed": False}, "outputs": {"9": {"images": [{"filename": "a"}]}}}
        }
        return httpx.Response(200, json=body)

    c = httpx.Client(transport=httpx.MockTransport(h), base_url="http://c")
    cl = ComfyClient("http://c", RunPodPodBackend("p", "http://c"), client=c, timeout=0.01)
    cl.poll_interval = 0
    with pytest.raises(ComfyError):
        cl.wait("p1")


def test_repr_hides_api_key() -> None:
    b = RunPodServerlessBackend("s", "http://x", api_key="SECRET-KEY")
    assert "SECRET" not in repr(b)
