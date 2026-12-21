from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from apps.common.jobqueue import JobQueue
from apps.scheduler.batch import MAX_BATCH, run_batch
from core.compliance.blocklist import find_violations
from core.prompts import PromptError, build_prompt, load_template
from tests.conftest import add_backend, stub_gate


def test_build_uses_fixed_descriptor_and_is_deterministic() -> None:
    a = build_prompt("lifestyle", "ohwx", 7)
    assert a == build_prompt("lifestyle", "ohwx", 7)
    assert a.prompt.startswith(" ".join(load_template("lifestyle")["fixed_descriptor"].split()))
    assert "{{" not in a.prompt and a.content_rating == "sfw" and "blurry" in a.negative_prompt
    assert find_violations(a.prompt) == []
    assert any(build_prompt("lifestyle", "ohwx", s).prompt != a.prompt for s in range(8))


def test_motion_template_builds() -> None:
    assert "realistic motion" in build_prompt("motion", "ohwx", 1).prompt


def test_overrides_only_from_template_lists() -> None:
    assert "during golden hour" in build_prompt("lifestyle", "ohwx", 1, {"time_of_day": "golden hour"}).prompt
    for bad in ({"time_of_day": "{{ 7*7 }}"}, {"nueva": "x"}):
        with pytest.raises(PromptError):
            build_prompt("lifestyle", "ohwx", 1, bad)


@pytest.mark.parametrize("trigger", ["", "{{ x }}", "a{%b%}", "x" * 80])
def test_bad_trigger_rejected(trigger: str) -> None:
    with pytest.raises(PromptError):
        build_prompt("lifestyle", trigger, 1)


@pytest.mark.parametrize("name", ["../x", "nope", "", "a/b"])
def test_bad_template_name(name: str) -> None:
    with pytest.raises(PromptError):
        load_template(name)


def test_blocklist_violation_is_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("core.prompts.find_violations", lambda t: ["término bloqueado: x"])
    with pytest.raises(PromptError, match="blocklist"):
        build_prompt("lifestyle", "ohwx", 1)


def test_batch_goes_through_gate_and_queue(client: TestClient, conn, queue: JobQueue, persona_id: str) -> None:  # type: ignore[no-untyped-def]
    add_backend(client)
    r = run_batch(conn, queue, stub_gate, persona_id=persona_id, template="lifestyle", count=3,
                  base_seed=100, workflow_name="txt2img_flux", key="d1")
    assert len(r.created) == 3 and not r.blocked and queue.size() == 3
    rows = conn.execute("SELECT content_rating,intended_use,status FROM jobs").fetchall()
    assert {(x["content_rating"], x["intended_use"], x["status"]) for x in rows} == {
        ("sfw", "internal", "queued")}
    a = conn.execute("SELECT actor FROM audit_log WHERE action='job.created'").fetchall()
    assert {x["actor"] for x in a} == {"scheduler"}
    again = run_batch(conn, queue, stub_gate, persona_id=persona_id, template="lifestyle",
                      count=3, base_seed=100, workflow_name="txt2img_flux", key="d1")
    assert again.skipped and queue.size() == 3


def test_batch_blocked_by_gate_is_not_queued(client: TestClient, conn, queue: JobQueue, persona_id: str) -> None:  # type: ignore[no-untyped-def]
    r = run_batch(conn, queue, stub_gate, persona_id=persona_id, template="lifestyle", count=2,
                  base_seed=1, workflow_name="txt2img_flux")  # sin backend activo
    assert len(r.blocked) == 2 and not r.created and queue.size() == 0


@pytest.mark.parametrize("count", [0, -1, MAX_BATCH + 1])
def test_batch_count_limits(client: TestClient, conn, queue: JobQueue, persona_id: str, count: int) -> None:  # type: ignore[no-untyped-def]
    with pytest.raises(ValueError):
        run_batch(conn, queue, stub_gate, persona_id=persona_id, template="lifestyle",
                  count=count, base_seed=1, workflow_name="txt2img_flux")
