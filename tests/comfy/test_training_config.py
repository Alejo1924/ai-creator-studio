from pathlib import Path

import yaml

TRAINING = Path(__file__).resolve().parents[2] / "training"


def test_lora_config() -> None:
    cfg = yaml.safe_load((TRAINING / "lora_persona.yaml").read_text(encoding="utf-8"))
    proc = cfg["config"]["process"][0]
    assert proc["trigger_word"] == "pers0na_ai"
    assert "persona_v1" in proc["datasets"][0]["folder_path"]


def test_dataset_plan_rules() -> None:
    plan = yaml.safe_load((TRAINING / "dataset_plan.yaml").read_text(encoding="utf-8"))
    assert plan["persona"]["fictional"] is True
    assert plan["persona"]["apparent_age_min"] >= 25
    assert plan["provenance"]["source"] == "generated_by_system"
    assert plan["provenance"]["third_party_images"] is False
    assert plan["provenance"]["face_swap"] is False
    assert plan["review"]["human_reviewer_required"] is True
    assert len(plan["images"]) == 20
    assert len({i["id"] for i in plan["images"]}) == 20
