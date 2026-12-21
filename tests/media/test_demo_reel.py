# mypy: disable-error-code="no-untyped-def"
import shutil
import subprocess
from pathlib import Path

import pytest

from core.media import has_watermark
from core.media._ffmpeg import MediaError, probe_duration
from tools.demo_reel import build_reel, clip_duration, list_references, main

needs_ffmpeg = pytest.mark.skipif(
    shutil.which("ffmpeg") is None or shutil.which("ffprobe") is None,
    reason="ffmpeg no disponible")


def _png(path: Path, color: str) -> None:
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i",
                    f"color=c={color}:s=400x600", "-frames:v", "1", str(path)], check=True)


def test_clip_duration_total_in_range():
    for n in range(1, 7):
        total = clip_duration(n) * n - (n - 1) * 0.8
        assert 10 <= total <= 20


def test_missing_refs(tmp_path):
    with pytest.raises(MediaError):
        list_references(tmp_path / "referencias")


def test_refuses_approved_output(tmp_path):
    with pytest.raises(MediaError):
        build_reel(tmp_path / "approved")


def test_natural_filter_does_not_touch_face():
    from tools.demo_reel import build_natural_filter
    f = build_natural_filter(5.0, 0)
    for banned in ("blur", "smooth", "gblur", "unsharp", "hue", "curves", "lut", "deshake"):
        assert banned not in f
    assert "zoompan" in f and "noise" in f and "Demostración IA" in f


@needs_ffmpeg
@pytest.mark.parametrize("style", ["natural", "classic"])
def test_styles_are_marked(tmp_path, style):
    refs = tmp_path / "referencias"
    refs.mkdir()
    for i, c in enumerate(["red", "blue"]):
        _png(refs / f"r{i}.png", c)
    out = build_reel(tmp_path, "x.mp4", style)
    assert has_watermark(out) and 10 <= probe_duration(out) <= 20


@needs_ffmpeg
def test_reel_is_vertical_marked_and_in_demo(tmp_path):
    refs = tmp_path / "referencias"
    refs.mkdir()
    for i, c in enumerate(["red", "green", "blue"]):
        _png(refs / f"r{i}.png", c)
    (refs / "nota.txt").write_text("no es imagen")
    assert main(["--persona-dir", str(tmp_path)]) == 0
    out = tmp_path / "demo" / "demo_reel_natural.mp4"
    assert out.is_file() and has_watermark(out)
    assert 10 <= probe_duration(out) <= 20
    size = subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
         "stream=width,height", "-of", "csv=p=0", str(out)],
        capture_output=True, text=True, check=True).stdout.strip()
    assert size == "1080,1920"
