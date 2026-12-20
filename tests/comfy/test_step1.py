from pathlib import Path

import pytest

from core.backends import step1
from core.compliance.blocklist import find_violations


def test_prompt_is_sfw_adult_and_passes_blocklist() -> None:
    assert find_violations(step1.PROMPT) == []
    assert step1.JOB.content_rating == "sfw"
    assert (step1.JOB.apparent_age_min or 0) >= 25
    assert "adult woman" in step1.PROMPT and "larger bust" not in step1.PROMPT


def test_dry_run_uses_mock_no_network(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert step1.main(["--image", "x", "--out", str(tmp_path / "o")], {"RUNPOD_API_KEY": "k"}) == 0
    assert '"mock": true' in capsys.readouterr().out


def test_execute_refused_without_owner_approval_or_key(tmp_path: Path) -> None:
    base = ["--image", "x", "--out", str(tmp_path), "--execute"]
    assert step1.main(base, {"RUNPOD_API_KEY": "k"}) == 2  # sin --owner-approved
    assert step1.main([*base, "--owner-approved"], {}) == 2  # sin clave
    assert step1.main([*base, "--owner-approved"], {"RUNPOD_API_KEY": " "}) == 2
