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
    sheet = p["reference_sheet"]
    assert sheet["use"] == "visual_spec_only"
    assert sheet["in_training"] is False and sheet["as_workflow_input"] is False
    assert all(f.endswith(".png") and "/" not in f for f in sheet["files"])
    # la hoja externa (gpt-image/Figma) no puede figurar como input del dataset
    blob = yaml.safe_dump(d)
    assert not any(f in blob for f in sheet["files"])
    assert "reference_files" not in d and "reference_dir" not in d
    assert "seed" not in blob.lower()


def test_reference_sheet_not_used_by_any_workflow_or_training_config() -> None:
    sheet = _plan()["reference_sheet"]["files"]
    root = TRAINING.parent
    wf_files = sorted(
        f for f in (root / "workflows").rglob("*")
        if f.is_file() and "__pycache__" not in f.parts  # se leen TODOS los archivos reales
    )
    paths = [TRAINING / "lora_persona.yaml", *wf_files]
    for path in paths:
        text = path.read_text("utf-8")
        assert not any(f in text for f in sheet), path.name
        assert "persona/referencias" not in text, path.name


def test_descriptor_passes_blocklist_and_is_medium() -> None:
    from core.compliance.blocklist import find_violations

    p = _plan()
    desc = " ".join(p["persona"]["fixed_descriptor"].split())
    assert find_violations(desc) == []
    assert desc.startswith("pers0na_ai,") and "rounded bust" in desc
    assert "medium bust" not in desc
    d = p["dataset"]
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
    assert 3.1 <= low <= 3.2 and 3.5 <= high <= 3.6  # 0,89 USD/h × 3,5-4 h
    assert round(vol, 2) == 4.5  # 50 GB × 0,09 USD/GB/mes (mensual)
    assert high + vol < c["reserve_usd"]
