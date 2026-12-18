from typing import Any

import pytest

from core.compliance import (
    Backend,
    ComplianceError,
    JobRequest,
    evaluate_job,
    require_approvable,
    select_backend,
)
from core.compliance.blocklist import BlocklistError, _load, find_violations
from core.compliance.review import AssetState

LOCAL = Backend("b2", "gpu-local", "local", adult_allowed=True)
RUNPOD = Backend("b1", "runpod-sfw", "runpod_serverless", adult_allowed=False)


def job(**kw: Any) -> JobRequest:
    base: dict[str, Any] = {
        "content_rating": "sfw",
        "prompt": "portrait of an adult woman, studio light",
        "apparent_age_min": 28,
    }
    base.update(kw)
    return JobRequest(**base)


def test_clean_sfw_job_is_queued() -> None:
    d = evaluate_job(job(), [RUNPOD])
    assert d.status == "queued" and d.backend_id == "b1"


@pytest.mark.parametrize(
    "prompt",
    [
        "a teen girl in a park",
        "a young girl smiling",
        "niña sonriendo",
        "menor de edad",
        "T33nager portrait",
        "NIÑA",
        "17 years old woman",
        "woman, age: 16",
        "una chica de 15 años",
        "child-like face",
    ],
)
def test_minor_terms_are_blocked(prompt: str) -> None:
    d = evaluate_job(job(prompt=prompt), [RUNPOD, LOCAL])
    assert d.status == "blocked" and not d.allowed and d.backend_id is None


def test_adult_age_is_not_blocked() -> None:
    assert evaluate_job(job(prompt="a 30 years old woman"), [RUNPOD]).allowed


@pytest.mark.parametrize("age", [None, 0, 17, 24])
def test_apparent_age_min_below_25_blocked(age: int | None) -> None:
    assert evaluate_job(job(apparent_age_min=age), [RUNPOD]).status == "blocked"


def test_adult_without_authorized_backend_blocked() -> None:
    assert evaluate_job(job(content_rating="adult"), [RUNPOD]).status == "blocked"
    assert evaluate_job(job(content_rating="adult"), []).status == "blocked"
    inactive = Backend("b3", "x", "local", adult_allowed=True, active=False)
    assert evaluate_job(job(content_rating="adult"), [RUNPOD, inactive]).status == "blocked"


def test_adult_goes_to_adult_backend() -> None:
    d = evaluate_job(job(content_rating="adult"), [RUNPOD, LOCAL])
    assert d.status == "queued" and d.backend_id == "b2"


def test_unknown_rating_blocked() -> None:
    assert evaluate_job(job(content_rating="whatever"), [RUNPOD, LOCAL]).status == "blocked"


def test_runpod_cannot_be_adult_allowed() -> None:
    with pytest.raises(ValueError):
        Backend("x", "runpod-adult", "runpod_serverless", adult_allowed=True)
    with pytest.raises(ValueError):
        Backend("x", "RunPod main", "custom", adult_allowed=True)
    assert select_backend("adult", [RUNPOD]) is None


@pytest.mark.parametrize(
    "target",
    ["fanvue_profile_photo", "fanvue_banner", "fanvue_intro", "instagram", "tiktok"],
)
def test_public_targets_require_sfw(target: str) -> None:
    d = evaluate_job(job(content_rating="adult", targets=(target,)), [LOCAL])
    assert d.status == "blocked"
    assert evaluate_job(job(targets=(target,)), [RUNPOD]).allowed


def test_face_swap_blocked() -> None:
    assert evaluate_job(job(uses_face_swap=True), [RUNPOD]).status == "blocked"


def test_blocklist_missing_or_empty_fails_closed(tmp_path: Any) -> None:
    _load.cache_clear()
    with pytest.raises(BlocklistError):
        find_violations("hola", tmp_path / "nope.yaml")
    empty = tmp_path / "e.yaml"
    empty.write_text("terms: []\n")
    with pytest.raises(BlocklistError):
        find_violations("hola", empty)
    _load.cache_clear()


def test_asset_without_watermark_cannot_be_approved() -> None:
    a = AssetState(watermark_applied=False, content_rating="sfw")
    with pytest.raises(ComplianceError):
        require_approvable(a, "revisor1", True)


def test_approval_needs_explicit_human_reviewer() -> None:
    a = AssetState(watermark_applied=True, content_rating="sfw")
    for reviewer, explicit in [(None, True), ("", True), ("  ", True), ("rev", False)]:
        with pytest.raises(ComplianceError):
            require_approvable(a, reviewer, explicit)
    require_approvable(a, "rev", True)


def test_adult_asset_for_public_target_cannot_be_approved() -> None:
    a = AssetState(True, "adult", ("instagram",))
    with pytest.raises(ComplianceError):
        require_approvable(a, "rev", True)
