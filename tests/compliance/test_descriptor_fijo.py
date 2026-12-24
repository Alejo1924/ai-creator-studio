"""El descriptor fijo del personaje (con proporciones en lenguaje neutro de moda) no dispara la blocklist."""
from pathlib import Path

import yaml

from core.compliance.blocklist import find_violations

TRAINING = Path(__file__).resolve().parents[2] / "training"
PROPORCIONES = (
    "curvy athletic build, strong and muscular but fuller, very large, full, rounded bust, "
    "pronounced hourglass figure, very narrow waist, toned abdomen, wide hips, "
    "full, firm rounded glutes from training, athletic toned legs, firm defined thighs"
)


def _descriptor() -> str:
    plan = yaml.safe_load((TRAINING / "dataset_plan.yaml").read_text(encoding="utf-8"))
    return str(plan["identity"]["fixed_descriptor"])


def test_descriptor_incluye_proporciones() -> None:
    assert PROPORCIONES in _descriptor()


def test_descriptor_no_dispara_blocklist() -> None:
    assert find_violations(_descriptor()) == []
    assert find_violations(f"pers0na_ai, adult woman in her late twenties, {PROPORCIONES}") == []


def test_lifestyle_yaml_no_dispara_blocklist() -> None:
    import itertools

    root = Path(__file__).resolve().parents[2]
    tpl = yaml.safe_load((root / "core" / "prompts" / "lifestyle.yaml").read_text(encoding="utf-8"))
    assert PROPORCIONES in tpl["fixed_descriptor"]
    v = tpl["variables"]
    for action, loc, tod, outfit in itertools.product(
        v["action"], v["location"], v["time_of_day"], v["outfit"]
    ):
        text = (
            tpl["positive"]
            .replace("{{ fixed_descriptor }}", tpl["fixed_descriptor"])
            .replace("{{ action }}", action)
            .replace("{{ location }}", loc)
            .replace("{{ time_of_day }}", tod)
            .replace("{{ outfit }}", outfit)
        )
        assert find_violations(text) == [], text
    assert find_violations(tpl["negative"]) == []


def test_captions_con_descriptor_no_disparan_blocklist() -> None:
    plan = yaml.safe_load((TRAINING / "dataset_plan.yaml").read_text(encoding="utf-8"))
    for img in plan["images"]:
        caption = f"pers0na_ai, {_descriptor()}, {img['shot']}, {img['angle']}, {img['light']}, {img['outfit']}"
        assert find_violations(caption) == [], caption
