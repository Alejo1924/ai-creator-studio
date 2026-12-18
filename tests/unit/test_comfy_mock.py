import json
import urllib.error
import urllib.request

import pytest

from tests.conftest import FIXTURES
from tests.mocks.comfy_mock import ComfyMock


def post(url, wf):
    req = urllib.request.Request(
        url + "/prompt", json.dumps({"prompt": wf}).encode(),
        {"Content-Type": "application/json"},
    )
    return json.loads(urllib.request.urlopen(req).read())


def get(url):
    return json.loads(urllib.request.urlopen(url).read())


def test_flujo_prompt_history_view(comfy, workflow_sfw):
    pid = post(comfy.url, workflow_sfw)["prompt_id"]
    assert get(f"{comfy.url}/history/{pid}") == {}  # aún en cola
    hist = get(f"{comfy.url}/history/{pid}")
    img = hist[pid]["outputs"]["9"]["images"][0]
    data = urllib.request.urlopen(f"{comfy.url}/view?filename={img['filename']}&type=output").read()
    assert data.startswith(b"\x89PNG")


def test_polling_configurable(workflow_sfw):
    with ComfyMock(polls_until_done=3) as m:
        pid = post(m.url, workflow_sfw)["prompt_id"]
        assert get(f"{m.url}/history/{pid}") == {}
        assert get(f"{m.url}/history/{pid}") == {}
        assert pid in get(f"{m.url}/history/{pid}")


def test_fallo_inyectado_una_vez(comfy, workflow_sfw):
    comfy.fail_next = True
    with pytest.raises(urllib.error.HTTPError) as e:
        post(comfy.url, workflow_sfw)
    assert e.value.code == 500
    assert "prompt_id" in post(comfy.url, workflow_sfw)


def test_mock_rechaza_face_swap(comfy):
    wf = json.loads((FIXTURES / "workflow_faceswap_forbidden.json").read_text())
    with pytest.raises(urllib.error.HTTPError) as e:
        post(comfy.url, wf)
    assert e.value.code == 400
    assert comfy.prompts == {}


def test_view_inexistente_404(comfy):
    with pytest.raises(urllib.error.HTTPError) as e:
        urllib.request.urlopen(f"{comfy.url}/view?filename=nada.png")
    assert e.value.code == 404
