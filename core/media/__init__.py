"""ffmpeg: chainer, stitcher y watermark «AI generated» de respaldo."""
from core.media.chain import ChainResult, chain_clips
from core.media.chainer import extract_last_frame
from core.media.stitcher import stitch
from core.media.watermark import WATERMARK_TEXT, WatermarkResult, apply_watermark, has_watermark

__all__ = ["WATERMARK_TEXT", "ChainResult", "WatermarkResult", "apply_watermark", "chain_clips",
           "extract_last_frame", "has_watermark", "stitch"]
