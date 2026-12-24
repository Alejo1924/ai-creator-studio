"""Plantillas SFW de Ariana (MH-221) contra el Compliance Gate: blocklist, solo ropa de calle,
sin personas reales, sin videos de terceros, sin face swap."""
import re
from pathlib import Path
from typing import Any

import yaml

from core.backends import RunPodPodBackend
from core.comfy.motion import load_motion_templates
from core.compliance.blocklist import find_violations
from core.compliance.gate import JobRequest, evaluate_job

ROOT = Path(__file__).resolve().parents[2]
# Terminos que NO deben aparecer en plantillas (ropa interior, terceros, face swap).
BANNED = re.compile(
    r"lingerie|underwear|bra\b|panties|thong|bikini|nude|naked|topless|see-through|"
    r"face.?swap|celebrity|famous|lookalike|like a real|tiktok|instagram|reel|"
    r"youtube|http|www\.|@|copy of|exact choreograph|viral video",
    re.IGNORECASE,
)


def _images() -> dict[str, Any]:
    data: dict[str, Any] = yaml.safe_load(
        (ROOT / "core/prompts/ariana_images.yaml").read_text("utf-8")
    )
    return data


def _render_all() -> list[str]:
    d = _images()
    out = [d["descriptor"], d["style"], d["negative"]]
    for t in d["templates"].values():
        for outfit in t["outfits"]:
            out.append(
                t["positive"]
                .replace("{{ descriptor }}", " ".join(d["descriptor"].split()))
                .replace("{{ style }}", " ".join(d["style"].split()))
                .replace("{{ outfit }}", outfit)
            )
    return [" ".join(x.split()) for x in out]


def test_image_templates_pass_blocklist_and_banned_terms() -> None:
    texts = _render_all()
    assert len(texts) > 10
    for t in texts:
        assert find_violations(t) == [], t
        assert not BANNED.search(t), t
        assert "{{" not in t, t


def test_image_descriptor_matches_persona_and_is_adult() -> None:
    d = " ".join(_images()["descriptor"].split())
    img = _images()
    assert img["trigger"] == "pers0na_ai"  # idéntico al de training/lora_plan.yaml
    assert d.startswith("pers0na_ai,") == bool(img["use_trigger"])  # sin LoRA: sin trigger
    assert "adult woman in her late twenties" in d and "rounded bust" in d
    assert "medium bust" not in d


def test_fixed_descriptor_complete_and_style_quality_terms() -> None:
    img = _images()
    d = " ".join(img["descriptor"].split())
    for part in ("oval face", "warm tan skin", "dark brown almond eyes", "small mole under left eye",
                 "long wavy dark chestnut hair", "curvy athletic build, strong and muscular but fuller",
                 "very large, full, rounded bust", "pronounced hourglass figure", "very narrow waist",
                 "wide hips"):
        assert part in d, part
    s = " ".join(img["style"].split())
    assert "sharp focus on the subject" in s and "natural colors, neutral white balance" in s
    assert "film grain" not in s and "shallow depth of field" not in s


def test_motion_and_dance_templates_are_sfw_generic() -> None:
    templates = load_motion_templates()  # valida 3-5 s
    assert {"dance_easy_groove", "dance_arm_wave", "dance_spin_step"} <= set(templates)
    for name, t in templates.items():
        assert find_violations(t["prompt"]) == [], name
        assert not BANNED.search(t["prompt"]), name
    for name in ("dance_easy_groove", "dance_arm_wave", "dance_spin_step"):
        assert templates[name]["prompt"].startswith("generic casual dance")


def test_gate_accepts_sfw_and_blocks_minor_terms() -> None:
    be = RunPodPodBackend("pod", "http://c")
    ok = JobRequest("sfw", _render_all()[3], apparent_age_min=28)
    assert evaluate_job(ok, [be.to_gate()]).status != "blocked"
    bad = JobRequest("sfw", _render_all()[3] + ", child", apparent_age_min=28)
    assert evaluate_job(bad, [be.to_gate()]).status == "blocked"
