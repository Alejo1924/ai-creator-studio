"""El descriptor fijo del personaje (con proporciones en lenguaje neutro de moda) no dispara la blocklist."""
from pathlib import Path

import yaml

from core.compliance.blocklist import find_violations

TRAINING = Path(__file__).resolve().parents[2] / "training"
PROPORCIONES = "athletic slim build, balanced proportions, medium bust, medium rounded hips"


def _descriptor() -> str:
    plan = yaml.safe_load((TRAINING / "dataset_plan.yaml").read_text(encoding="utf-8"))
    return str(plan["identity"]["fixed_descriptor"])


def test_descriptor_incluye_proporciones() -> None:
    assert PROPORCIONES in _descriptor()


def test_descriptor_no_dispara_blocklist() -> None:
    assert find_violations(_descriptor()) == []
    assert find_violations(f"pers0na_ai, adult woman in her late twenties, {PROPORCIONES}") == []


def test_captions_con_descriptor_no_disparan_blocklist() -> None:
    plan = yaml.safe_load((TRAINING / "dataset_plan.yaml").read_text(encoding="utf-8"))
    for img in plan["images"]:
        caption = f"pers0na_ai, {_descriptor()}, {img['shot']}, {img['angle']}, {img['light']}, {img['outfit']}"
        assert find_violations(caption) == [], caption
