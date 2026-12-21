"""Un solo descriptor fijo de Ariana (MH-219, req. 7.1): toda copia debe ser idéntica."""
from pathlib import Path
from typing import Any

import yaml

from core.backends import step1
from core.compliance.blocklist import find_violations
from core.prompts.persona_descriptor import DESCRIPTOR, FULL_DESCRIPTOR, TRIGGER

ROOT = Path(__file__).resolve().parents[2]


def _y(rel: str) -> Any:
    return yaml.safe_load((ROOT / rel).read_text("utf-8"))


def _n(text: str) -> str:
    return " ".join(str(text).split())


def test_constant_is_adult_sfw_and_passes_blocklist() -> None:
    assert find_violations(FULL_DESCRIPTOR) == []
    assert TRIGGER == "pers0na_ai" and FULL_DESCRIPTOR.startswith(f"{TRIGGER}, adult woman")
    assert "late twenties" in DESCRIPTOR and "small mole under left eye" in DESCRIPTOR
    assert "dark brown almond eyes" in DESCRIPTOR and "medium bust" in DESCRIPTOR
    assert "larger bust" not in DESCRIPTOR and "green eyes" not in DESCRIPTOR


def test_every_config_copy_equals_the_constant() -> None:
    assert _n(_y("core/prompts/lifestyle.yaml")["fixed_descriptor"]) == FULL_DESCRIPTOR
    assert _n(_y("core/prompts/ariana_images.yaml")["descriptor"]) == FULL_DESCRIPTOR
    assert _n(_y("training/lora_plan.yaml")["persona"]["fixed_descriptor"]) == FULL_DESCRIPTOR
    assert _n(_y("training/dataset_plan.yaml")["identity"]["fixed_descriptor"]) == DESCRIPTOR
    assert step1.DESCRIPTOR == FULL_DESCRIPTOR


def test_lora_sample_prompts_use_descriptor_and_pass_gate() -> None:
    cfg = _y("training/lora_persona.yaml")
    prompts = cfg["config"]["process"][0]["sample"]["prompts"]
    assert prompts
    for p in prompts:
        assert _n(p).startswith(FULL_DESCRIPTOR), p
        assert find_violations(p) == [], p


def test_no_divergent_copy_anywhere_in_repo_config_or_code() -> None:
    files = [
        *(ROOT / "core").rglob("*.py"),
        *(ROOT / "core").rglob("*.yaml"),
        *(ROOT / "training").glob("*.yaml"),
        *(ROOT / "workflows").glob("*.yaml"),
    ]
    marker = "pers0na_ai, adult woman"
    for f in files:
        text = _n(f.read_text("utf-8").replace('" "', ""))
        i = text.find(marker)
        while i != -1:
            assert text[i : i + len(FULL_DESCRIPTOR)] == FULL_DESCRIPTOR, f"{f.name}: copia distinta"
            i = text.find(marker, i + 1)
        assert "green eyes" not in text, f.name
