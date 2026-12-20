"""Watermarker real sobre core.media (ffmpeg). El flag final sale de finalize_video, nunca
del workflow (req. 7.3)."""

from __future__ import annotations

import tempfile
from pathlib import Path

from apps.common.ports import ComfyOutput
from core.comfy.motion import finalize_video


class CoreMediaWatermarker:
    """apply() delega en finalize_video. has_watermark() no puede inspeccionar el contenido
    sin reprocesarlo: solo da True para el output que finalize_video marcó en esta instancia;
    para cualquier otro responde False y el respaldo se aplica (fallo cerrado)."""

    def __init__(self) -> None:
        self._last: ComfyOutput | None = None

    def apply(self, output: ComfyOutput) -> ComfyOutput:
        self._last = None
        ext = ".mp4" if output.kind == "video" else ".png"
        with tempfile.TemporaryDirectory() as d:
            raw, out = Path(d) / f"raw{ext}", Path(d) / f"out{ext}"
            raw.write_bytes(output.data)
            res = finalize_video(raw, out)
            output.watermark_applied = bool(res.watermark_applied)
            if res.watermark_applied:
                output.data = Path(res.path).read_bytes()
                self._last = output
        return output

    def has_watermark(self, output: ComfyOutput) -> bool:
        return output is self._last and output.watermark_applied
