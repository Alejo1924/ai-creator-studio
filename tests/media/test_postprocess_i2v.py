# mypy: disable-error-code="no-untyped-def"
import inspect
import json
import shutil
import subprocess
from pathlib import Path

import pytest

from core.media import has_watermark
from core.media._ffmpeg import MediaError
from core.media.postprocess import build_vertical_filter, postprocess_i2v
from tools.postprocess_i2v import main

needs_ffmpeg = pytest.mark.skipif(
    shutil.which("ffmpeg") is None or shutil.which("ffprobe") is None,
    reason="ffmpeg no disponible")


def _clip(path: Path, size: str = "1280x720") -> Path:
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i",
                    f"testsrc=s={size}:d=2:r=24", "-pix_fmt", "yuv420p", str(path)], check=True)
    return path


def _dims(p: Path) -> str:
    return subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
                           "stream=width,height", "-of", "csv=p=0", str(p)],
                          capture_output=True, text=True, check=True).stdout.strip()


def test_focus_validation():
    with pytest.raises(MediaError):
        build_vertical_filter(1.5)


def test_no_skip_option():
    params = set(inspect.signature(postprocess_i2v).parameters)
    assert not any("water" in p or "skip" in p for p in params)


def test_refuses_approved_dir(tmp_path):
    clip = tmp_path / "c.mp4"
    clip.write_bytes(b"x")
    with pytest.raises(MediaError):
        postprocess_i2v(clip, tmp_path / "approved")


@needs_ffmpeg
@pytest.mark.parametrize("size", ["1280x720", "720x1280", "1000x1000"])
def test_vertical_marked_package(tmp_path, size):
    pkg = postprocess_i2v(_clip(tmp_path / "c.mp4", size), tmp_path / "demo", focus_x=0.3)
    assert _dims(pkg.video) == "1080,1920"
    assert has_watermark(pkg.video) and pkg.watermark_applied
    assert pkg.poster.is_file() and pkg.poster.stat().st_size > 0
    data = json.loads(pkg.manifest.read_text(encoding="utf-8"))
    assert data["watermark_applied"] is True and len(data["source_sha256"]) == 64


@needs_ffmpeg
def test_cli_and_max_seconds(tmp_path):
    clip = _clip(tmp_path / "c.mp4")
    assert main([str(clip), "--out-dir", str(tmp_path / "o"), "--max-seconds", "1"]) == 0
    assert has_watermark(tmp_path / "o" / "i2v_sample.mp4")
    assert main([str(tmp_path / "no.mp4"), "--out-dir", str(tmp_path / "o")]) == 1
