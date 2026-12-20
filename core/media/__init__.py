"""ffmpeg: chainer, stitcher y watermark «AI generated» de respaldo."""
from core.media.chainer import extract_last_frame
from core.media.stitcher import stitch
from core.media.watermark import WATERMARK_TEXT, WatermarkResult, apply_watermark

__all__ = ["WATERMARK_TEXT", "WatermarkResult", "apply_watermark", "extract_last_frame", "stitch"]
