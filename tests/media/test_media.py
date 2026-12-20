# mypy: disable-error-code="no-untyped-def"
import inspect
import shutil
import subprocess
from pathlib import Path

import pytest

from core.media import WATERMARK_TEXT, apply_watermark, extract_last_frame, stitch
from core.media._ffmpeg import MediaError
from core.media.chainer import build_last_frame_cmd
from core.media.stitcher import build_concat_filter, build_xfade_filter
from core.media.watermark import build_drawtext_filter

HAS_FFMPEG = shutil.which("ffmpeg") is not None and shutil.which("ffprobe") is not None
needs_ffmpeg = pytest.mark.skipif(not HAS_FFMPEG, reason="ffmpeg no disponible")


def test_last_frame_cmd_seeks_from_end():
    cmd = build_last_frame_cmd("ffmpeg", Path("a.mp4"), Path("o.png"))
    assert "-sseof" in cmd and "-update" in cmd and cmd[-1] == "o.png"


def test_concat_filter():
    assert build_concat_filter(3) == "[0:v][1:v][2:v]concat=n=3:v=1:a=0[v]"


def test_xfade_offsets():
    f = build_xfade_filter([5.0, 5.0, 5.0], 1.0)
    assert "offset=4.000" in f and "offset=8.000" in f and f.endswith("[v2]")


def test_xfade_rejects_bad_fade():
    with pytest.raises(MediaError):
        build_xfade_filter([5.0, 0.4], 0.5)
    with pytest.raises(MediaError):
        build_xfade_filter([5.0], 0.5)


def test_watermark_text_fixed():
    assert WATERMARK_TEXT == "AI generated"
    assert "AI generated" in build_drawtext_filter()


def test_watermark_has_no_skip_option():
    assert set(inspect.signature(apply_watermark).parameters) == {"src", "out", "fontfile"}


def test_missing_input(tmp_path):
    with pytest.raises(MediaError):
        apply_watermark(tmp_path / "no.png", tmp_path / "o.png")
    with pytest.raises(MediaError):
        extract_last_frame(tmp_path / "no.mp4", tmp_path / "o.png")


def test_stitch_needs_two(tmp_path):
    with pytest.raises(MediaError):
        stitch([tmp_path / "a.mp4"], tmp_path / "o.mp4")


def _mkclip(path: Path, color: str) -> Path:
    subprocess.run(
        ["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i",
         f"color=c={color}:s=160x120:d=2:r=24", "-pix_fmt", "yuv420p", str(path)],
        check=True)
    return path


@needs_ffmpeg
def test_chain_and_stitch_integration(tmp_path):
    a, b = _mkclip(tmp_path / "a.mp4", "red"), _mkclip(tmp_path / "b.mp4", "blue")
    assert extract_last_frame(a, tmp_path / "last.png").stat().st_size > 0
    assert stitch([a, b], tmp_path / "cat.mp4").stat().st_size > 0
    assert stitch([a, b], tmp_path / "xf.mp4", mode="xfade", fade=0.5).stat().st_size > 0


@needs_ffmpeg
def test_watermark_image_integration(tmp_path):
    img = tmp_path / "i.png"
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i",
                    "color=c=gray:s=320x240", "-frames:v", "1", str(img)], check=True)
    try:
        res = apply_watermark(img, tmp_path / "w.png")
    except MediaError as exc:
        pytest.skip(f"drawtext no disponible: {exc}")
    assert res.watermark_applied is True and res.path.is_file()
