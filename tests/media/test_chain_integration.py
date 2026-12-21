# mypy: disable-error-code="no-untyped-def"
"""Integración del encadenado de 3 clips con un mock de ComfyUI (sin GPU ni red)."""
import shutil
import subprocess
from pathlib import Path

import pytest

from core.media import chain_clips, extract_last_frame, has_watermark, stitch
from core.media._ffmpeg import MediaError

pytestmark = pytest.mark.skipif(
    shutil.which("ffmpeg") is None or shutil.which("ffprobe") is None,
    reason="ffmpeg no disponible")


def _ff(*args: str) -> None:
    subprocess.run(["ffmpeg", "-y", "-v", "error", *args], check=True)


class MockComfy:
    """Imita el generador Wan I2V: el clip i arranca desde init_image (continuidad)."""

    def __init__(self, workflow_marks: bool):
        self.workflow_marks = workflow_marks
        self.init_images: list[Path] = []

    def __call__(self, init_image: Path, index: int, work: Path) -> Path:
        self.init_images.append(init_image)
        out = work / f"clip_{index}.mp4"
        meta = ["-metadata", "comment=AI generated"] if self.workflow_marks else []
        _ff("-loop", "1", "-i", str(init_image), "-t", "1.5", "-r", "24",
            "-vf", f"hue=h={index * 40}", "-pix_fmt", "yuv420p", *meta, str(out))
        return out


@pytest.fixture
def first_image(tmp_path: Path) -> Path:
    img = tmp_path / "first.png"
    _ff("-f", "lavfi", "-i", "color=c=teal:s=160x120", "-frames:v", "1", str(img))
    return img


@pytest.mark.parametrize("workflow_marks", [True, False])
@pytest.mark.parametrize("mode", ["concat", "xfade"])
def test_three_clip_chain_is_watermarked(tmp_path, first_image, workflow_marks, mode):
    gen = MockComfy(workflow_marks)
    res = chain_clips(gen, first_image, tmp_path / "final.mp4", n_clips=3,
                      workdir=tmp_path / "w", mode=mode)
    assert len(res.clips) == 3 and len(res.frames) == 2
    # Continuidad: clip 0 usa la imagen inicial; clips 1 y 2 usan el último frame previo.
    assert gen.init_images == [first_image, res.frames[0], res.frames[1]]
    assert all(f.is_file() for f in res.frames)
    assert res.watermark_applied is True
    assert has_watermark(res.path)
    assert all(has_watermark(c) for c in res.clips)


def test_stitch_unmarked_clips_gets_backup_watermark(tmp_path):
    a, b = tmp_path / "a.mp4", tmp_path / "b.mp4"
    for p, c in ((a, "red"), (b, "blue")):
        _ff("-f", "lavfi", "-i", f"color=c={c}:s=160x120:d=1:r=24", "-pix_fmt", "yuv420p", str(p))
    assert not has_watermark(a)
    out = stitch([a, b], tmp_path / "o.mp4")
    assert has_watermark(out)


def test_has_watermark_false_without_metadata(tmp_path):
    p = tmp_path / "x.mp4"
    _ff("-f", "lavfi", "-i", "color=c=red:s=160x120:d=1:r=24", "-pix_fmt", "yuv420p", str(p))
    assert has_watermark(p) is False


def test_generator_failure_aborts_chain(tmp_path, first_image):
    def bad(init: Path, i: int, work: Path) -> Path:
        return work / "missing.mp4"
    with pytest.raises(MediaError):
        chain_clips(bad, first_image, tmp_path / "o.mp4", workdir=tmp_path / "w")
    assert not (tmp_path / "o.mp4").exists()


def test_chain_has_no_skip_watermark_option():
    import inspect
    params = set(inspect.signature(chain_clips).parameters)
    assert not any("water" in p or "skip" in p for p in params)


def test_last_frame_of_chain_input_exists(tmp_path, first_image):
    gen = MockComfy(True)
    clip = gen(first_image, 0, tmp_path)
    assert extract_last_frame(clip, tmp_path / "f.png").stat().st_size > 0
