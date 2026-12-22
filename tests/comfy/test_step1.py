from pathlib import Path

import pytest

from core.backends import step1
from core.compliance.blocklist import find_violations


def test_prompt_is_sfw_adult_and_passes_blocklist() -> None:
    assert find_violations(step1.PROMPT) == []
    assert step1.JOB.content_rating == "sfw"
    assert (step1.JOB.apparent_age_min or 0) >= 25
    assert "adult woman" in step1.PROMPT and "larger bust" not in step1.PROMPT


def test_realism_prompt_single_descriptor_and_workflow() -> None:
    import yaml

    from core.comfy import load_workflow
    from core.prompts import TEMPLATES_DIR

    y = yaml.safe_load((TEMPLATES_DIR / "ariana_images.yaml").read_text("utf-8"))
    assert step1.PROMPT.startswith(" ".join(y["descriptor"].split()))  # descriptor único
    for term in ("smartphone", "natural window daylight", "skin texture", "9:16"):
        assert term in step1.PROMPT
    for term in ("plastic skin", "airbrushed", "cgi", "anime"):
        assert term in step1.NEGATIVE
    assert find_violations(step1.NEGATIVE) == []
    assert step1.NEGATIVE == " ".join(y["negative"].split())  # sin copias a mano
    built = step1._workflow()  # lo que realmente se envía a ComfyUI
    texts = {n["_meta"]["title"]: n["inputs"]["text"]
             for n in built.values() if n["class_type"] == "CLIPTextEncode"}
    assert texts["Positive"] == step1.PROMPT and texts["Negative"] == step1.NEGATIVE != ""
    wf = load_workflow(step1.WORKFLOW)  # sin LoRA ni face swap; marca dentro del workflow
    classes = {n["class_type"] for n in wf.values()}
    assert "LoraLoader" not in classes and "AIGeneratedWatermark" in classes
    latent = next(n for n in wf.values() if n["class_type"] == "EmptyLatentImage")["inputs"]
    assert latent["height"] > latent["width"]  # vertical


def test_dry_run_uses_mock_no_network(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert step1.main(["--image", "x", "--out", str(tmp_path / "o")], {"RUNPOD_API_KEY": "k"}) == 0
    assert '"mock": true' in capsys.readouterr().out


def test_execute_refused_without_owner_approval_or_key(tmp_path: Path) -> None:
    base = ["--image", "x", "--out", str(tmp_path), "--execute"]
    assert step1.main(base, {"RUNPOD_API_KEY": "k"}) == 2  # sin --owner-approved
    assert step1.main([*base, "--owner-approved"], {}) == 2  # sin clave
    assert step1.main([*base, "--owner-approved"], {"RUNPOD_API_KEY": " "}) == 2
