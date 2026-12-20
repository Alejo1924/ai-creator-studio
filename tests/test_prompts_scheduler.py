from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from apps.common.jobqueue import JobQueue
from apps.scheduler.batch import MAX_BATCH, run_batch
from core.prompts import PromptError, build_prompt, load_template
from tests.conftest import add_backend, stub_gate


def test_build_is_deterministic_and_uses_trigger() -> None:
    a = build_prompt("lifestyle", "ohwx", 7)
    b = build_prompt("lifestyle", "ohwx", 7)
    assert a == b and a.prompt.startswith("ohwx,") and a.content_rating == "sfw"
    assert "{{" not in a.prompt and "blurry" in a.negative_prompt
    assert any(build_prompt("lifestyle", "ohwx", s).prompt != a.prompt for s in range(8))


def test_motion_template_builds() -> None:
    assert "realistic motion" in build_prompt("motion", "ohwx", 1).prompt


def test_overrides_only_from_template_lists() -> None:
    ok = build_prompt("lifestyle", "ohwx", 1, {"time_of_day": "sunset"})
    assert "during sunset" in ok.prompt
    with pytest.raises(PromptError):
        build_prompt("lifestyle", "ohwx", 1, {"time_of_day": "{{ 7*7 }}"})
    with pytest.raises(PromptError):
        build_prompt("lifestyle", "ohwx", 1, {"nueva": "x"})


@pytest.mark.parametrize("trigger", ["", "{{ x }}", "a{%b%}", "x" * 80])
def test_bad_trigger_rejected(trigger: str) -> None:
    with pytest.raises(PromptError):
        build_prompt("lifestyle", trigger, 1)


@pytest.mark.parametrize("name", ["../x", "nope", "", "a/b"])
def test_bad_template_name(name: str) -> None:
    with pytest.raises(PromptError):
        load_template(name)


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


def test_batch_blocked_by_gate_is_not_queued(client: TestClient, conn, queue: JobQueue, persona_id: str) -> None:  # type: ignore[no-untyped-def]
    # Sin backend activo el Gate bloquea: nada llega a la cola.
    r = run_batch(conn, queue, stub_gate, persona_id=persona_id, template="lifestyle", count=2,
                  base_seed=1, workflow_name="txt2img_flux")
    assert len(r.blocked) == 2 and not r.created and queue.size() == 0


def test_batch_with_unknown_workflow_blocked(client: TestClient, conn, queue: JobQueue, persona_id: str) -> None:  # type: ignore[no-untyped-def]
    add_backend(client)
    r = run_batch(conn, queue, stub_gate, persona_id=persona_id, template="lifestyle", count=1,
                  base_seed=1, workflow_name="no_existe")
    assert len(r.blocked) == 1 and queue.size() == 0


def test_batch_key_is_idempotent(client: TestClient, conn, queue: JobQueue, persona_id: str) -> None:  # type: ignore[no-untyped-def]
    add_backend(client)
    kw = {"persona_id": persona_id, "template": "lifestyle", "count": 2, "base_seed": 5,
          "workflow_name": "txt2img_flux", "key": "dia-1"}
    run_batch(conn, queue, stub_gate, **kw)  # type: ignore[arg-type]
    again = run_batch(conn, queue, stub_gate, **kw)  # type: ignore[arg-type]
    assert again.skipped and queue.size() == 2


@pytest.mark.parametrize("count", [0, -1, MAX_BATCH + 1])
def test_batch_count_limits(client: TestClient, conn, queue: JobQueue, persona_id: str, count: int) -> None:  # type: ignore[no-untyped-def]
    with pytest.raises(ValueError):
        run_batch(conn, queue, stub_gate, persona_id=persona_id, template="lifestyle",
                  count=count, base_seed=1, workflow_name="txt2img_flux")
