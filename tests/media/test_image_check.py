# mypy: disable-error-code="no-untyped-def"
import shutil
from pathlib import Path

import pytest
from PIL import Image

from core.media._ffmpeg import MediaError
from core.media.image_check import (
    MIN_DIFF_PIXELS,
    count_diff_pixels,
    has_image_watermark,
    mark_image_verified,
)

needs_ffmpeg = pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg no disponible")


def _img(path: Path, size=(640, 480), color=(120, 130, 140)) -> Path:
    Image.new("RGB", size, color).save(path)
    return path


def test_identical_images_have_no_watermark(tmp_path):
    a, b = _img(tmp_path / "a.png"), _img(tmp_path / "b.png")
    assert count_diff_pixels(a, b) == 0
    assert has_image_watermark(a, b) is False  # sin marca => falla cerrado


def test_size_mismatch_or_missing_fails_closed(tmp_path):
    a = _img(tmp_path / "a.png")
    b = _img(tmp_path / "b.png", size=(320, 240))
    assert has_image_watermark(a, b) is False
    assert has_image_watermark(a, tmp_path / "no.png") is False
    corrupt = tmp_path / "c.png"
    corrupt.write_bytes(b"no es png")
    assert has_image_watermark(a, corrupt) is False


def test_small_change_below_threshold_rejected(tmp_path):
    a = _img(tmp_path / "a.png")
    img = Image.open(a).copy()
    for x in range(10):
        img.putpixel((x, 0), (255, 255, 255))
    b = tmp_path / "b.png"
    img.save(b)
    assert 0 < count_diff_pixels(a, b) < MIN_DIFF_PIXELS
    assert has_image_watermark(a, b) is False


def test_threshold_cannot_be_lowered(tmp_path):
    a = _img(tmp_path / "a.png")
    with pytest.raises(MediaError):
        has_image_watermark(a, a, min_diff_pixels=1)


@needs_ffmpeg
@pytest.mark.parametrize("ext", [".png", ".jpg"])
def test_mark_image_verified(tmp_path, ext):
    src = _img(tmp_path / f"s{ext}")
    res = mark_image_verified(src, tmp_path / f"o{ext}")
    assert res.watermark_applied is True and res.path.is_file()
    assert has_image_watermark(src, res.path)
    assert src.exists()


@needs_ffmpeg
def test_remove_source_only_after_success(tmp_path):
    src = _img(tmp_path / "s.png")
    mark_image_verified(src, tmp_path / "o.png", remove_source=True)
    assert not src.exists() and (tmp_path / "o.png").exists()


def test_failed_verification_deletes_output(tmp_path, monkeypatch):
    src = _img(tmp_path / "s.png")

    def fake_apply(s, o, fontfile=None):
        shutil.copy(s, o)  # copia SIN marca

    monkeypatch.setattr("core.media.image_check.apply_watermark", fake_apply)
    with pytest.raises(MediaError):
        mark_image_verified(src, tmp_path / "o.png", remove_source=True)
    assert not (tmp_path / "o.png").exists()  # copia sin marca borrada
    assert src.exists()  # el original no se borra si falló


def test_rejects_non_image(tmp_path):
    v = tmp_path / "v.mp4"
    v.write_bytes(b"x")
    with pytest.raises(MediaError):
        mark_image_verified(v, tmp_path / "o.mp4")
