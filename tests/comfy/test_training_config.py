from pathlib import Path

import yaml

from core.compliance.blocklist import find_violations

TRAINING = Path(__file__).resolve().parents[2] / "training"


def _plan() -> dict:  # type: ignore[type-arg]
    return yaml.safe_load((TRAINING / "dataset_plan.yaml").read_text(encoding="utf-8"))  # type: ignore[no-any-return]


def test_lora_config() -> None:
    cfg = yaml.safe_load((TRAINING / "lora_persona.yaml").read_text(encoding="utf-8"))
    proc = cfg["config"]["process"][0]
    assert proc["trigger_word"] == "pers0na_ai"
    for ds in proc["datasets"]:
        assert ds["folder_path"].startswith("/workspace/dataset/")
        assert ".." not in ds["folder_path"]
    assert not any(
        str(v).startswith(("http://", "https://")) for v in proc["datasets"][0].values()
    )


def test_dataset_plan_rules() -> None:
    plan = _plan()
    assert plan["persona"]["fictional"] is True
    assert plan["persona"]["apparent_age_min"] >= 25
    assert plan["provenance"]["source"] == "generated_by_system"
    assert plan["provenance"]["third_party_images"] is False
    assert plan["provenance"]["face_swap"] is False
    assert plan["review"]["human_reviewer_required"] is True
    assert plan["review"]["reject_if_identity_mismatch"] is True
    assert plan["identity"]["reference_is_system_asset"] is True
    assert plan["watermark"]["training_images_have_watermark"] is True
    assert len(plan["images"]) == 20
    assert len({i["id"] for i in plan["images"]}) == 20


def test_plan_and_samples_pass_blocklist() -> None:
    plan = _plan()
    texts = [plan["identity"]["fixed_descriptor"]]
    texts += [" ".join(str(v) for v in i.values()) for i in plan["images"]]
    cfg = yaml.safe_load((TRAINING / "lora_persona.yaml").read_text(encoding="utf-8"))
    texts += cfg["config"]["process"][0]["sample"]["prompts"]
    for t in texts:
        assert find_violations(t) == [], t
