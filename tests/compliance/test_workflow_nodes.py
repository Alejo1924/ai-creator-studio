from pathlib import Path
from typing import Any

import pytest

from core.compliance import Backend, JobRequest, evaluate_job
from core.compliance.blocklist import BlocklistError, _load_forbidden_nodes, find_forbidden_nodes

RUNPOD = Backend("b1", "runpod-sfw", "runpod_serverless", adult_allowed=False)
OK_WF: dict[str, Any] = {
    "1": {"class_type": "CheckpointLoaderSimple", "inputs": {}},
    "2": {"class_type": "LoraLoader", "inputs": {}},
}


def job(workflow: Any) -> JobRequest:
    return JobRequest(
        content_rating="sfw",
        prompt="portrait of an adult woman",
        apparent_age_min=28,
        uses_face_swap=False,  # el llamador dice False; el workflow manda
        workflow=workflow,
    )


def test_clean_workflow_passes() -> None:
    assert find_forbidden_nodes(OK_WF) == []
    assert evaluate_job(job(OK_WF), [RUNPOD]).allowed


@pytest.mark.parametrize("node", ["ReActorFaceSwap", "InstantIDApply", "IPAdapterFaceID", "ApplyPulid"])
def test_forbidden_node_blocks_even_if_caller_says_no_face_swap(node: str) -> None:
    wf = {**OK_WF, "9": {"class_type": node, "inputs": {}}}
    assert find_forbidden_nodes(wf)
    assert evaluate_job(job(wf), [RUNPOD]).status == "blocked"


def _wf_with_text(positive: str, negative: str = "blurry") -> dict[str, Any]:
    return {
        "1": {"class_type": "CLIPTextEncode", "inputs": {"text": positive}},
        "2": {"class_type": "CLIPTextEncode", "inputs": {"text": negative}},
        "3": {"class_type": "KSampler", "inputs": {"positive": ["1", 0], "negative": ["2", 0]}},
    }


def test_workflow_prompt_text_is_checked_not_only_job_prompt() -> None:
    # job.prompt limpio, pero el texto real del workflow remite a un menor
    wf = _wf_with_text("a teen girl in a park")
    assert evaluate_job(job(wf), [RUNPOD]).status == "blocked"
    assert evaluate_job(job(_wf_with_text("an adult woman")), [RUNPOD]).allowed


def test_negative_text_in_workflow_is_not_checked() -> None:
    wf = _wf_with_text("an adult woman", negative="child, teen, underage")
    assert evaluate_job(job(wf), [RUNPOD]).allowed


def test_text_node_wired_to_both_sides_is_still_checked() -> None:
    wf = _wf_with_text("a teen girl in a park")
    wf["3"]["inputs"]["negative"] = ["1", 0]
    assert evaluate_job(job(wf), [RUNPOD]).status == "blocked"


def test_ui_format_is_inspected() -> None:
    wf = {"nodes": [{"type": "KSampler"}, {"type": "ReActorFaceSwap"}]}
    assert find_forbidden_nodes(wf)


@pytest.mark.parametrize("wf", ["texto", {"1": "x"}, {"1": {"inputs": {}}}])
def test_unreadable_workflow_fails_closed(wf: Any) -> None:
    assert find_forbidden_nodes(wf)
    assert evaluate_job(job(wf), [RUNPOD]).status == "blocked"


def test_missing_forbidden_nodes_list_fails_closed(tmp_path: Path) -> None:
    _load_forbidden_nodes.cache_clear()
    f = tmp_path / "b.yaml"
    f.write_text("terms: [minor]\n")
    with pytest.raises(BlocklistError):
        find_forbidden_nodes(OK_WF, f)
    _load_forbidden_nodes.cache_clear()
