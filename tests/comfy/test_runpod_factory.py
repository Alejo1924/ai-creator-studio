import pytest

from core.backends import RunPodPodBackend, RunPodServerlessBackend
from core.backends.factory import build_runpod_backend
from core.backends.mock import MockRunPodBackend
from core.comfy import ComfyError, load_workflow
from core.compliance.gate import JobRequest

SFW = JobRequest("sfw", "a woman reading a book in a cafe", apparent_age_min=25)


@pytest.mark.parametrize("kind", ["runpod_pod", "runpod_serverless"])
@pytest.mark.parametrize("key", ["", "   "])
def test_empty_key_uses_mock(kind: str, key: str) -> None:
    b = build_runpod_backend(kind, "b", "http://x", {"RUNPOD_API_KEY": key})
    assert isinstance(b, MockRunPodBackend) and b.adult_allowed is False
    assert b.type == kind
    _, data = b.run_workflow(load_workflow("image_sfw_v1"), SFW)
    assert data == [b"MOCK_PNG"] and b.calls == 1


def test_mock_still_goes_through_gate_and_adult_blocked() -> None:
    b = build_runpod_backend("runpod_pod", "b", "http://x", {})
    for job in (
        JobRequest("adult", "a woman reading", apparent_age_min=25),
        JobRequest("sfw", "a child in a cafe", apparent_age_min=25),
    ):
        with pytest.raises(ComfyError):
            b.run_workflow(load_workflow("image_sfw_v1"), job)
    assert isinstance(b, MockRunPodBackend) and b.calls == 0


def test_real_backends_get_default_cap_3_and_env_cap() -> None:
    env = {"RUNPOD_API_KEY": "k", "RUNPOD_COST_PER_HOUR_USD": "0.89"}
    p = build_runpod_backend("runpod_pod", "p", "http://c", env)
    s = build_runpod_backend("runpod_serverless", "s", "http://s", env)
    assert isinstance(p, RunPodPodBackend) and p.max_cost_usd == 3.0
    assert isinstance(s, RunPodServerlessBackend) and s.max_cost_usd == 3.0
    p2 = build_runpod_backend(
        "runpod_pod", "p", "http://c", {**env, "RUNPOD_MAX_COST_PER_JOB_USD": "0.5"}
    )
    assert isinstance(p2, RunPodPodBackend) and p2.max_cost_usd == 0.5
    assert p.adult_allowed is False and s.adult_allowed is False
    assert p.rate.usd_per_hour == 0.89 and p.rate.verified is False


@pytest.mark.parametrize("bad", ["abc", "0", "-1", "nan", "inf"])
def test_invalid_cap_fails_closed(bad: str) -> None:
    with pytest.raises(ValueError):
        build_runpod_backend("runpod_pod", "p", "http://c", {"RUNPOD_MAX_COST_PER_JOB_USD": bad})


def test_unknown_kind_and_key_not_in_repr() -> None:
    with pytest.raises(ValueError):
        build_runpod_backend("local", "p", "http://c", {})
    env = {"RUNPOD_API_KEY": "topsecret", "RUNPOD_COST_PER_HOUR_USD": "1.34"}
    s = build_runpod_backend("runpod_serverless", "s", "http://s", env)
    assert "topsecret" not in repr(s)


@pytest.mark.parametrize("kind", ["runpod_pod", "runpod_serverless"])
def test_real_key_without_rate_fails_closed(kind: str) -> None:
    with pytest.raises(ValueError):
        build_runpod_backend(kind, "b", "http://x", {"RUNPOD_API_KEY": "k"})
    with pytest.raises(ValueError):
        build_runpod_backend(
            kind, "b", "http://x", {"RUNPOD_API_KEY": "k", "RUNPOD_COST_PER_HOUR_USD": "0"}
        )
