"""MH-295: las 24 variaciones SFW del dataset pasan la blocklist y llevan el descriptor adulto."""
from pathlib import Path

import yaml

from core.compliance.blocklist import find_violations

ROOT = Path(__file__).resolve().parents[2]
YAML = ROOT / "core" / "prompts" / "ariana_images.yaml"


def _cfg() -> dict:  # type: ignore[type-arg]
    return yaml.safe_load(YAML.read_text(encoding="utf-8"))  # type: ignore[no-any-return]


def test_son_24_variaciones_unicas() -> None:
    vs = _cfg()["dataset"]["variations"]
    assert len(vs) == 24
    assert len({v["id"] for v in vs}) == 24
    assert len({v["prompt"] for v in vs}) == 24


def test_cobertura_de_planos_angulos_y_luces() -> None:
    vs = _cfg()["dataset"]["variations"]
    assert {v["shot"] for v in vs} == {"portrait", "medium shot", "full body"}
    assert {v["angle"] for v in vs} == {"frontal", "three-quarter", "profile"}
    assert {v["light"] for v in vs} == {"window", "golden hour", "warm interior", "overcast"}


def test_variaciones_pasan_blocklist_y_llevan_descriptor_adulto() -> None:
    cfg = _cfg()
    assert cfg["dataset"]["apparent_age_min"] >= 25
    descriptor = " ".join(str(cfg["descriptor"]).split())
    for v in cfg["dataset"]["variations"]:
        assert descriptor in v["prompt"], v["id"]
        assert "adult woman in her late twenties" in v["caption"], v["id"]
        assert "9:16" in v["prompt"], v["id"]
        for campo in ("prompt", "caption"):
            assert find_violations(v[campo]) == [], (v["id"], campo)
        for prohibido in ("film grain", "shallow depth of field", "pers0na_ai"):
            assert prohibido not in v["prompt"] and prohibido not in v["caption"], v["id"]
    assert find_violations(cfg["dataset"]["negative"]) == []
