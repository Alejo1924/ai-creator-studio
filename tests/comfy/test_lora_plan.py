from pathlib import Path
from typing import Any

import yaml

TRAINING = Path(__file__).resolve().parents[2] / "training"


def _plan() -> dict[str, Any]:
    data: dict[str, Any] = yaml.safe_load((TRAINING / "lora_plan.yaml").read_text("utf-8"))
    return data


def test_plan_provenance_and_rules() -> None:
    p = _plan()
    assert p["persona"]["fictional"] is True and p["persona"]["apparent_age_min"] >= 25
    assert p["persona"]["rating"] == "sfw"
    d = p["dataset"]
    assert d["generated_by_system_only"] is True
    assert d["third_party_images"] is False and d["face_swap"] is False
    assert d["human_review_per_image"] is True and d["never_publishable"] is True
    assert p["training"]["requires_owner_approval"] is True
    assert d["target_dir"].startswith("/workspace/dataset/") and ".." not in d["target_dir"]
    assert d["reference_dir"].startswith("/data/proyectos/ai-creator-studio/persona/")
    assert all(f.endswith(".png") and "/" not in f for f in d["reference_files"])
    assert "00_hoja_referencia.png" not in d["reference_files"]


def test_descriptor_passes_blocklist_and_is_medium() -> None:
    from core.compliance.blocklist import find_violations

    p = _plan()
    desc = " ".join(p["persona"]["fixed_descriptor"].split())
    assert find_violations(desc) == []
    assert desc.startswith("pers0na_ai,") and "medium bust" in desc
    assert "larger bust" not in desc
    d = p["dataset"]
    assert d["reference_is_system_asset"] is False
    assert d["reject_if_apparent_age_below"] >= 25 and d["reject_if_resembles_real_person"]


def test_plan_matches_lora_config() -> None:
    p = _plan()
    cfg = yaml.safe_load((TRAINING / "lora_persona.yaml").read_text("utf-8"))
    proc = cfg["config"]["process"][0]
    assert proc["trigger_word"] == p["persona"]["trigger_word"]
    assert proc["datasets"][0]["folder_path"] == p["dataset"]["target_dir"]
    assert proc["train"]["steps"] == p["training"]["steps"]


def test_cost_estimate_only_uses_verified_rates_and_flags_the_rest() -> None:
    c = _plan()["costs"]
    assert c["usd_per_hour_4090"]["verified"] is True
    assert c["training_hours"]["verified"] is False  # estimación propia: debe quedar marcada
    low = c["usd_per_hour_4090"]["low"] * c["training_hours"]["low"]
    high = c["usd_per_hour_4090"]["high"] * c["training_hours"]["high"]
    vol = c["volume_gb"] * c["usd_per_gb_month"]["value"] * c["volume_months"]
    assert 2.4 <= low <= 2.5 and 3.5 <= high <= 3.6  # ≈ $2,5-3,6 como en PERSONA.md
    assert round(vol, 2) == 3.5
    assert high + vol < c["reserve_usd"]
