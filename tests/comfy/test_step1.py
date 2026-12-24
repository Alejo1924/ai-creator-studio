from pathlib import Path
from typing import Any

import pytest

from core.backends import step1
from core.compliance.blocklist import find_violations


def test_workflow_v2_flux_guidance_and_mandatory_watermark() -> None:
    from core.comfy import load_workflow

    wf = load_workflow("image_sfw_step1_v2", {"Positive": {"text": "t"}, "Sampler": {"seed": 1}})
    kinds = {n["class_type"] for n in wf.values()}
    assert "FluxGuidance" in kinds and "AIGeneratedWatermark" in kinds
    sampler = next(n for n in wf.values() if n["_meta"]["title"] == "Sampler")
    assert sampler["inputs"]["cfg"] == 1.0  # FLUX dev: el guidance va en FluxGuidance
    guid = next(n for n in wf.values() if n["class_type"] == "FluxGuidance")
    assert 2.0 <= guid["inputs"]["guidance"] <= 3.2


def test_prompt_is_sfw_adult_and_passes_blocklist() -> None:
    assert find_violations(step1.PROMPT) == []
    assert step1.JOB.content_rating == "sfw"
    assert (step1.JOB.apparent_age_min or 0) >= 25
    assert "adult woman" in step1.PROMPT and "larger bust" not in step1.PROMPT


def test_realism_prompt_single_source_is_ariana_images_yaml() -> None:
    """Descriptor, estilo y negativo salen SOLO de ariana_images.yaml (sin copias a mano en step1)."""
    import yaml

    from core.comfy import load_workflow
    from core.prompts import TEMPLATES_DIR

    y = yaml.safe_load((TEMPLATES_DIR / "ariana_images.yaml").read_text("utf-8"))
    descriptor = " ".join(y["descriptor"].split())
    assert step1.DESCRIPTOR == descriptor and step1.STYLE == " ".join(y["style"].split())
    assert step1.NEGATIVE == " ".join(y["negative"].split())
    assert step1.PROMPT == f"{descriptor}, {step1.SCENE}, {step1.STYLE}"
    assert descriptor.startswith("adult woman in her late twenties")  # descriptor adulto fijo
    assert step1.JOB.apparent_age_min == 28 and step1.JOB.content_rating == "sfw"
    assert "cafe" in step1.SCENE  # escena neutra
    for term in ("smartphone", "natural window daylight", "skin texture", "9:16", "realistic photograph"):
        assert term in step1.PROMPT
    for term in ("film grain", "shallow depth of field"):  # MH-316: fuera del estilo
        assert term not in step1.PROMPT
    for term in ("plastic skin", "airbrushed", "cgi", "anime"):
        assert term in step1.NEGATIVE
    assert find_violations(step1.PROMPT) == [] and find_violations(step1.NEGATIVE) == []
    built = step1._workflow()  # lo que realmente se envía a ComfyUI (v1)
    texts = {n["_meta"]["title"]: n["inputs"]["text"]
             for n in built.values() if n["class_type"] == "CLIPTextEncode"}
    assert texts["Positive"] == step1.PROMPT and texts["Negative"] == step1.NEGATIVE != ""
    v2 = step1.variant_workflow(step1.default_variants(1)[0])  # y lo que envía cada variante (v2)
    texts2 = {n["_meta"]["title"]: n["inputs"]["text"]
              for n in v2.values() if n["class_type"] == "CLIPTextEncode"}
    assert texts2 == texts
    for wf in (load_workflow(step1.WORKFLOW), v2):  # sin LoRA ni face swap; marca dentro del workflow
        classes = {n["class_type"] for n in wf.values()}
        assert "LoraLoader" not in classes and "AIGeneratedWatermark" in classes
        latent = next(n for n in wf.values() if n["class_type"] == "EmptyLatentImage")["inputs"]
        assert latent["height"] > latent["width"]  # vertical


def test_dry_run_uses_mock_no_network(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert step1.main(["--image", "x", "--out", str(tmp_path / "o")], {"RUNPOD_API_KEY": "k"}) == 0
    assert '"mock": true' in capsys.readouterr().out


def test_check_auth_is_read_only_and_never_prints_key(capsys: pytest.CaptureFixture[str]) -> None:
    import httpx

    from core.backends.runpod_lifecycle import RunPodApi

    seen: list[tuple[str, str, str]] = []

    def handler(req: httpx.Request) -> httpx.Response:
        seen.append((req.method, req.url.host, req.url.path))
        return httpx.Response(200, json={"pods": [{"id": "p1", "name": "otro"}]})

    def factory(key: str) -> RunPodApi:
        c = httpx.Client(transport=httpx.MockTransport(handler), base_url="https://api.runpod.io/v2",
                         headers={"Authorization": f"Bearer {key}"})
        return RunPodApi(key, client=c)

    assert step1.main(["--check-auth"], {"RUNPOD_API_KEY": "SECRETO123"}, factory) == 0
    out = capsys.readouterr()
    assert "SECRETO123" not in out.out + out.err and '"auth_ok": true' in out.out
    assert seen == [("GET", "api.runpod.io", "/v2/pods")]  # solo lectura, host/ruta v2 documentados


def test_check_auth_no_key_and_bad_key(capsys: pytest.CaptureFixture[str]) -> None:
    import httpx

    from core.backends.runpod_lifecycle import RunPodApi

    assert step1.main(["--check-auth"], {}) == 2  # sin clave no llama a RunPod

    def factory(key: str) -> RunPodApi:
        c = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(401)),
                         base_url="https://api.runpod.io/v2")
        return RunPodApi(key, client=c)

    assert step1.main(["--check-auth"], {"RUNPOD_API_KEY": "k"}, factory) == 1
    assert '"auth_ok": false' in capsys.readouterr().out


def test_base_url_is_documented_v2_host() -> None:
    from core.backends.runpod_lifecycle import BASE_URL

    assert BASE_URL == "https://api.runpod.io/v2"


def test_cap_usd_default_limits_and_owner_approval(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    seen: list[float] = []

    def fake_execute(api: object, image: str, out: Path, **kw: float) -> dict[str, object]:
        seen.append(kw["cap_usd"])
        return {"terminated": True, "errors": []}

    monkeypatch.setattr(step1, "execute", fake_execute)
    base = ["--image", "x", "--out", str(tmp_path), "--execute", "--owner-approved"]
    env = {"RUNPOD_API_KEY": "k", "HF_MODEL_REVISION": "a" * 40}
    fac = lambda key: object()
    assert step1.main(base, env, fac) == 0 and seen == [0.50]  # type: ignore[arg-type,list-item]
    assert step1.main([*base, "--cap-usd", "1.51"], env, fac) == 2  # type: ignore[arg-type]
    assert step1.main([*base, "--cap-usd", "0"], env, fac) == 2  # type: ignore[arg-type]
    no_flag = ["--image", "x", "--out", str(tmp_path), "--execute", "--cap-usd", "1.0"]
    assert step1.main(no_flag, env, fac) == 2  # type: ignore[arg-type]
    assert "--owner-approved" in capsys.readouterr().err
    assert seen == [0.50]  # nada de lo rechazado llegó a execute
    assert step1.main([*base, "--cap-usd", "1.50"], env, fac) == 0 and seen[-1] == 1.50  # type: ignore[arg-type]


def test_execute_refused_without_owner_approval_or_key(tmp_path: Path) -> None:
    base = ["--image", "x", "--out", str(tmp_path), "--execute"]
    assert step1.main(base, {"RUNPOD_API_KEY": "k"}) == 2  # sin --owner-approved
    assert step1.main([*base, "--owner-approved"], {}) == 2  # sin clave
    assert step1.main([*base, "--owner-approved"], {"RUNPOD_API_KEY": " "}) == 2


def test_execute_requires_pinned_hf_revision_before_creating_pod(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    created: list[str] = []

    def factory(key: str) -> object:
        created.append(key)
        return object()

    base = ["--image", "x", "--out", str(tmp_path), "--execute", "--owner-approved"]
    env = {"RUNPOD_API_KEY": "k"}
    assert step1.main(base, env, factory) == 2  # type: ignore[arg-type]
    assert "HF_MODEL_REVISION" in capsys.readouterr().err
    for bad in ("main", "MASTER", "HEAD", "a b", "../x", "x;rm"):
        assert step1.main([*base, "--hf-model-revision", bad], env, factory) == 2  # type: ignore[arg-type]
    assert created == []  # nunca se llegó a crear el cliente/pod
    seen: list[str] = []

    def fake_execute(api: object, image: str, out: Path, **kw: Any) -> dict[str, object]:
        seen.append(kw["model_revision"])
        return {"terminated": True, "errors": []}

    monkeypatch.setattr(step1, "execute", fake_execute)
    assert step1.main([*base, "--hf-model-revision", "v1.0"], env, factory) == 0  # type: ignore[arg-type]
    assert step1.main(base, {**env, "HF_MODEL_REVISION": "b" * 40}, factory) == 0  # type: ignore[arg-type]
    assert seen == ["v1.0", "b" * 40]


def test_model_url_uses_revision_not_main() -> None:
    rev = "c" * 40
    assert step1.model_url(rev).endswith(f"/resolve/{rev}/{step1.MODEL_FILE}")
    assert "/resolve/main/" not in step1.model_url(rev)
    with pytest.raises(ValueError):
        step1.model_url("")
