from pathlib import Path
from typing import Any

import pytest

from core.backends import RunPodPodBackend
from core.comfy import ComfyError, WorkflowError, i2v_flow
from core.comfy.i2v_flow import run_i2v
from core.compliance.gate import JobRequest
from core.media.watermark import WatermarkResult
from tests.comfy.test_comfy_backends import mock_comfy

JOB = JobRequest("sfw", "a woman walking in a city", apparent_age_min=25)
APPROVED = ["frente_01.png"]


def _kw(tmp_path: Path, **over: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "template": "gentle_breeze",
        "input_image": "frente_01.png",
        "seed": 3,
        "approved": APPROVED,
        "asset_rating": "sfw",
        "pending_dir": tmp_path / "pending",
    }
    base.update(over)
    return base


def _fake_finalize(ok: bool) -> Any:
    def f(raw: Path | str, out: Path | str) -> WatermarkResult:
        Path(out).write_bytes(b"MP4")
        return WatermarkResult(Path(out), ok)

    return f


def test_happy_path_writes_only_to_pending(tmp_path: Path, monkeypatch: Any) -> None:
    monkeypatch.setattr(i2v_flow, "finalize_video", _fake_finalize(True))
    calls: list[str] = []
    b = RunPodPodBackend("pod", "http://c", client=mock_comfy(calls))
    r = run_i2v(b, JOB, **_kw(tmp_path))
    assert r.watermark_applied and r.path is not None
    assert r.path.parent == tmp_path / "pending" and r.path.exists()
    assert calls[0] == "/prompt"


def test_no_watermark_means_no_output(tmp_path: Path, monkeypatch: Any) -> None:
    monkeypatch.setattr(i2v_flow, "finalize_video", _fake_finalize(False))
    b = RunPodPodBackend("pod", "http://c", client=mock_comfy())
    r = run_i2v(b, JOB, **_kw(tmp_path))
    assert r.watermark_applied is False and r.path is None


@pytest.mark.parametrize(
    "name", ["../x.png", "a/b.png", "ajena.png", "FRENTE.png", "frente_01.jpg"]
)
def test_bad_or_unapproved_image_zero_post(tmp_path: Path, name: str) -> None:
    calls: list[str] = []
    b = RunPodPodBackend("pod", "http://c", client=mock_comfy(calls))
    with pytest.raises(WorkflowError):
        run_i2v(b, JOB, **_kw(tmp_path, input_image=name))
    assert calls == []


def test_job_rating_below_asset_rating_blocked(tmp_path: Path) -> None:
    calls: list[str] = []
    b = RunPodPodBackend("pod", "http://c", client=mock_comfy(calls))
    with pytest.raises(WorkflowError):
        run_i2v(b, JOB, **_kw(tmp_path, asset_rating="adult"))
    assert calls == [] and not (tmp_path / "pending").exists()


def test_gate_blocks_minor_terms_zero_post(tmp_path: Path) -> None:
    calls: list[str] = []
    b = RunPodPodBackend("pod", "http://c", client=mock_comfy(calls))
    bad = JobRequest("sfw", "child", apparent_age_min=25)
    with pytest.raises(ComfyError):
        run_i2v(b, bad, **_kw(tmp_path))
    assert calls == []
