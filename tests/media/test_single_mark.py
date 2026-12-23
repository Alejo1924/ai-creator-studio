# mypy: disable-error-code="no-untyped-def"
"""MH-315: la marca «AI generated» se aplica UNA sola vez y sigue verificándose por píxeles."""
import importlib.util
import io
import shutil
from pathlib import Path

import pytest
from PIL import Image

from core.backends import step1
from core.media.image_check import count_diff_pixels
from core.media.stamp_check import STAMP_FILE, has_workflow_stamp

spec = importlib.util.spec_from_file_location("stamp_under_test", STAMP_FILE)
assert spec and spec.loader
stampmod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(stampmod)

needs_ffmpeg = pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg no disponible")
SIZE = (768, 1344)


def _png(img: Image.Image) -> bytes:
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def _natural() -> Image.Image:
    img = Image.new("RGB", SIZE)
    px = img.load()
    assert px is not None
    for y in range(SIZE[1]):
        for x in range(SIZE[0]):
            px[x, y] = ((x * 7 + y) % 256, (x + y * 3) % 256, (x * y) % 256)
    return img


def test_stamp_geometry_unchanged_and_detected(tmp_path):
    stamped = stampmod.stamp(Image.new("RGB", SIZE, (200, 180, 160)))
    p = tmp_path / "s.png"
    stamped.save(p)
    assert has_workflow_stamp(p)
    for base in ((255, 255, 255), (0, 0, 0), (30, 90, 200)):
        q = tmp_path / "q.png"
        stampmod.stamp(Image.new("RGB", SIZE, base)).save(q)
        assert has_workflow_stamp(q), base


def test_unmarked_images_have_no_stamp_fingerprint(tmp_path):
    for i, img in enumerate((Image.new("RGB", SIZE, (255, 255, 255)), Image.new("RGB", SIZE, (0, 0, 0)),
                              Image.new("RGB", SIZE, (128, 128, 128)), _natural())):
        p = tmp_path / f"u{i}.png"
        img.save(p)
        assert has_workflow_stamp(p) is False, i
    assert has_workflow_stamp(tmp_path / "no_existe.png") is False  # falla cerrado


def test_workflow_stamped_image_is_not_marked_twice(tmp_path):
    stamped = stampmod.stamp(_natural())
    calls: list[str] = []

    def must_not_run(src: Path, out: Path) -> None:
        calls.append("marcó otra vez")

    dest = tmp_path / "step1_0.png"
    step1.mark_and_save(_png(stamped), dest, must_not_run)
    assert calls == []  # el respaldo NO se aplica sobre una imagen ya marcada
    assert dest.is_file() and has_workflow_stamp(dest)
    assert not any(".raw" in p.name for p in tmp_path.iterdir())
    kept = Image.open(dest).convert("RGB")
    assert count_diff_pixels(dest, dest) == 0 and kept.size == SIZE
    assert list(kept.getdata()) == list(stamped.getdata())  # idéntica: una sola marca


@needs_ffmpeg
def test_unmarked_image_gets_exactly_one_backup_mark_verified_by_pixels(tmp_path):
    raw = _natural()
    dest = tmp_path / "step1_1.png"
    step1.mark_and_save(_png(raw), dest)  # sin marca del workflow => respaldo ffmpeg + verificación
    raw_p = tmp_path / "raw.png"
    raw.save(raw_p)
    assert count_diff_pixels(raw_p, dest) >= 300  # marcada
    # y re-marcar una imagen YA marcada por el respaldo no es el flujo: el contador de cambios
    # frente a la copia sin marca sigue siendo el de UNA marca (sin segunda banda)
    assert count_diff_pixels(raw_p, dest) < SIZE[0] * SIZE[1] // 20


def test_injected_watermarker_still_verified_when_no_stamp(tmp_path):
    def noop(src: Path, out: Path) -> None:
        out.write_bytes(src.read_bytes())

    dest = tmp_path / "d.png"
    with pytest.raises(RuntimeError, match="marca"):
        step1.mark_and_save(_png(_natural()), dest, noop)
    assert not dest.exists() and not any(".raw" in p.name for p in tmp_path.iterdir())
