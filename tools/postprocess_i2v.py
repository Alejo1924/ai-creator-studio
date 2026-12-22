"""CLI: post-proceso del clip I2V real -> muestra 9:16 con «AI generated» en persona/demo/."""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from core.media._ffmpeg import MediaError
from core.media.postprocess import postprocess_i2v

DEFAULT_OUT = Path("/data/proyectos/ai-creator-studio/persona/demo")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Post-proceso del clip I2V (9:16 + watermark)")
    ap.add_argument("clip", type=Path)
    ap.add_argument("--out-dir", type=Path, default=DEFAULT_OUT)
    ap.add_argument("--name", default="i2v_sample")
    ap.add_argument("--focus-x", type=float, default=0.5, help="0=izquierda, 1=derecha")
    ap.add_argument("--focus-y", type=float, default=0.5, help="0=arriba, 1=abajo")
    ap.add_argument("--max-seconds", type=float, default=None)
    a = ap.parse_args(argv)
    try:
        pkg = postprocess_i2v(a.clip, a.out_dir, name=a.name, focus_x=a.focus_x,
                              focus_y=a.focus_y, max_seconds=a.max_seconds)
    except MediaError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    print(f"Muestra: {pkg.video} | póster: {pkg.poster} | manifiesto: {pkg.manifest}")
    print("Pendiente de revisión humana; no está en approved/.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
