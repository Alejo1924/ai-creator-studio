import base64
import json

import httpx
import pytest

from core.backends import (
    BackendBlocked,
    LocalBackend,
    RunPodPodBackend,
    RunPodServerlessBackend,
    select_backend,
)
from core.comfy import ComfyClient, ComfyError, WorkflowError, load_workflow


def mock_comfy() -> httpx.Client:
    def h(req: httpx.Request) -> httpx.Response:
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


def test_load_workflow_params_and_watermark() -> None:
    wf = load_workflow(
        "image_sfw_v1", {"Positive": {"text": "a woman reading"}, "Sampler": {"seed": 7}}
    )
    assert wf["3"]["inputs"]["text"] == "a woman reading"
    assert wf["6"]["inputs"]["seed"] == 7
    assert any(n["class_type"] == "AIGeneratedWatermark" for n in wf.values())


def test_workflow_rejects_faceswap_and_missing_watermark(tmp_path) -> None:  # type: ignore[no-untyped-def]
    bad = {"1": {"class_type": "ReActorFaceSwap", "inputs": {}}}
    nowm = {"1": {"class_type": "SaveImage", "inputs": {}}}
    (tmp_path / "bad.json").write_text(json.dumps(bad))
    (tmp_path / "nowm.json").write_text(json.dumps(nowm))
    with pytest.raises(WorkflowError):
        load_workflow("bad", directory=tmp_path)
    with pytest.raises(WorkflowError):
        load_workflow("nowm", directory=tmp_path)
    with pytest.raises(WorkflowError):
        load_workflow("../x")


def test_client_run() -> None:
    wf = load_workflow("image_sfw_v1")
    res, data = ComfyClient("http://c", client=mock_comfy(), poll_interval=0).run(wf)
    assert res.prompt_id == "p1" and data == [b"PNG"]


def test_pod_and_local_run() -> None:
    wf = load_workflow("image_sfw_v1")
    assert RunPodPodBackend("pod", "http://c", client=mock_comfy()).run_workflow(wf)[1] == [b"PNG"]
    assert LocalBackend("loc", "http://c", client=mock_comfy()).run_workflow(wf)[1] == [b"PNG"]


def _counting_client(calls: list[str]) -> httpx.Client:
    def h(req: httpx.Request) -> httpx.Response:
        calls.append(req.url.path)
        return httpx.Response(200, json={"prompt_id": "p1", "id": "j"})

    return httpx.Client(transport=httpx.MockTransport(h), base_url="http://c")


def test_submit_rejects_faceswap_without_http() -> None:
    wf = load_workflow("image_sfw_v1")
    wf["20"] = {"class_type": "ReActorFaceSwap", "inputs": {}}
    calls: list[str] = []
    with pytest.raises(ComfyError):
        ComfyClient("http://c", client=_counting_client(calls)).submit(wf)
    sl = RunPodServerlessBackend("s", "http://c", client=_counting_client(calls))
    with pytest.raises(ComfyError):
        sl.run_workflow(wf)
    assert calls == []


def test_watermark_orphan_and_params_rejected() -> None:
    wf = load_workflow("image_sfw_v1")
    wf["9"]["inputs"]["images"] = ["7", 0]  # SaveImage se salta el watermark
    calls: list[str] = []
    with pytest.raises(ComfyError):
        ComfyClient("http://c", client=_counting_client(calls)).submit(wf)
    assert calls == []
    with pytest.raises(WorkflowError):
        load_workflow("image_sfw_v1", {"Watermark": {"text": ""}})


def test_wait_requires_completed() -> None:
    def h(req: httpx.Request) -> httpx.Response:
        img = {"filename": "a.png"}
        body = {"p1": {"status": {"completed": False}, "outputs": {"9": {"images": [img]}}}}
        return httpx.Response(200, json=body)

    c = httpx.Client(transport=httpx.MockTransport(h), base_url="http://c")
    with pytest.raises(ComfyError):
        ComfyClient("http://c", client=c, poll_interval=0, timeout=0.01).wait("p1")


def test_repr_hides_api_key() -> None:
    b = RunPodServerlessBackend("s", "http://x", api_key="SECRET-KEY")
    assert "SECRET" not in repr(b)


def test_serverless_run() -> None:
    def h(req: httpx.Request) -> httpx.Response:
        if req.url.path == "/run":
            return httpx.Response(200, json={"id": "j"})
        out = {"images": [{"data": base64.b64encode(b"X").decode()}]}
        return httpx.Response(200, json={"status": "COMPLETED", "output": out})

    c = httpx.Client(transport=httpx.MockTransport(h), base_url="http://s")
    b = RunPodServerlessBackend("sl", "http://s", client=c, poll_interval=0)
    assert b.run_workflow(load_workflow("image_sfw_v1"))[1] == [b"X"]


def test_runpod_always_adult_false() -> None:
    with pytest.raises(ValueError):
        RunPodPodBackend("p", "http://x", adult_allowed=True)
    b = RunPodServerlessBackend("s", "http://x")
    assert b.adult_allowed is False
    with pytest.raises(ValueError):
        b.adult_allowed = True


def test_routing() -> None:
    pod = RunPodPodBackend("pod", "http://x")
    local = LocalBackend("loc", "http://y", adult_allowed=True)
    assert select_backend("sfw", [pod, local]) is pod
    assert select_backend("adult", [pod, local]) is local
    with pytest.raises(BackendBlocked):
        select_backend("adult", [pod])
    local.active = False
    with pytest.raises(BackendBlocked):
        select_backend("adult", [pod, local])
