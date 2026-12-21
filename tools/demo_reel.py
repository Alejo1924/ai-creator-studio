"""Demo sin costo: pieza vertical 9:16 (10-20 s) con las PNG aprobadas del personaje.

Ken Burns suave (zoompan) + transiciones xfade + texto «Demostración IA» + watermark
«AI generated» (core/media, obligatorio: no existe opción para omitirlo).
Solo ffmpeg local: sin GPU, sin RunPod, sin costo. La salida va a persona/demo/ y NUNCA a
approved/: sigue requiriendo revisión humana antes de cualquier uso (sección 7.4).
"""
from __future__ import annotations

import argparse
import sys
import tempfile
from pathlib import Path

from core.media import has_watermark, stitch
from core.media._ffmpeg import MediaError, require_binary, run
from core.media.watermark import apply_watermark

DEFAULT_PERSONA = Path("/data/proyectos/ai-creator-studio/persona")
DEMO_TEXT = "Demostración IA"
W, H, FPS = 1080, 1920, 25
FADE_S = 0.8
TARGET_S = 15.0
MAX_IMAGES = 6


def list_references(refs: Path) -> list[Path]:
    if not refs.is_dir():
        raise MediaError(f"No existe la carpeta de referencias: {refs}")
    imgs = sorted(p for p in refs.iterdir() if p.is_file() and p.suffix.lower() == ".png")
    if not imgs:
        raise MediaError(f"No hay PNG aprobadas en {refs}")
    return imgs[:MAX_IMAGES]


def clip_duration(n: int) -> float:
    """Duración por clip para que el total (con solapes xfade) quede ~15 s (rango 10-20)."""
    d = (TARGET_S + (n - 1) * FADE_S) / n
    return round(d, 2)


def build_natural_filter(duration: float, index: int) -> str:
    """Estilo fotográfico: la foto NO se redibuja ni se retoca (sin suavizado ni filtros de cara).

    Solo cámara virtual: zoom lento + respiración (±0,6 %) + deriva mínima, sobre una copia
    ampliada 2x para que el movimiento sea sub-píxel y sin temblor. Grano fino temporal y un
    ajuste de color casi nulo. Texto nítido encima del grano. Sin mapa de profundidad no hay
    parallax real: es movimiento de cámara sobre una foto fija, no vídeo con movimiento real.
    """
    frames = int(duration * FPS)
    sign = 1 if index % 2 == 0 else -1
    zoom = f"1.02+0.05*on/{frames}+0.006*sin(on/{FPS}*2*PI/4)"
    x = f"iw/2-(iw/zoom/2)+{sign}*0.012*iw*sin(on/{FPS}*2*PI/9)"
    y = f"ih/2-(ih/zoom/2)+0.006*ih*sin(on/{FPS}*2*PI/7)"
    return (
        f"scale={W * 2}:{H * 2}:force_original_aspect_ratio=increase:flags=lanczos,"
        f"crop={W * 2}:{H * 2},"
        f"zoompan=z='{zoom}':x='{x}':y='{y}':d={frames}:s={W}x{H}:fps={FPS},"
        "eq=contrast=1.02:saturation=1.0,"
        "noise=alls=5:allf=t,"
        f"drawtext=text='{DEMO_TEXT}':fontcolor=white:fontsize=56:box=1:boxcolor=black@0.35:"
        f"boxborderw=12:x=(w-text_w)/2:y=h*0.08,format=yuv420p"
    )


def build_clip_filter(duration: float, index: int, style: str = "natural") -> str:
    if style == "natural":
        return build_natural_filter(duration, index)
    frames = int(duration * FPS)
    inc = 0.15 / frames  # zoom total ≤ 15 %: movimiento suave
    z = f"min(zoom+{inc:.6f},1.15)" if index % 2 == 0 else f"if(eq(on,0),1.15,max(zoom-{inc:.6f},1.0))"
    return (
        f"scale={W * 3 // 2}:{H * 3 // 2}:force_original_aspect_ratio=increase,"
        f"crop={W * 3 // 2}:{H * 3 // 2},"
        f"zoompan=z='{z}':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d={frames}:s={W}x{H}:fps={FPS},"
        f"drawtext=text='{DEMO_TEXT}':fontcolor=white:fontsize=64:box=1:boxcolor=black@0.45:"
        f"boxborderw=14:x=(w-text_w)/2:y=h*0.08,format=yuv420p"
    )


def make_clip(img: Path, out: Path, duration: float, index: int, style: str = "natural") -> Path:
    run([require_binary("ffmpeg"), "-y", "-v", "error", "-loop", "1", "-i", str(img),
         "-vf", build_clip_filter(duration, index, style), "-t", f"{duration}", "-r", str(FPS),
         "-c:v", "libx264", "-pix_fmt", "yuv420p", str(out)])
    return out


def build_reel(persona_dir: Path, out_name: str = "demo_reel.mp4", style: str = "natural") -> Path:
    out_dir = persona_dir / "demo"
    if "approved" in {p.lower() for p in out_dir.parts}:
        raise MediaError("La demo no puede escribirse en approved/")
    imgs = list_references(persona_dir / "referencias")
    out_dir.mkdir(parents=True, exist_ok=True)
    out = out_dir / out_name
    d = clip_duration(len(imgs))
    with tempfile.TemporaryDirectory(prefix="demo_reel_") as tmp:
        tmpd = Path(tmp)
        clips = [make_clip(img, tmpd / f"c{i}.mp4", d, i, style) for i, img in enumerate(imgs)]
        if len(clips) == 1:
            apply_watermark(clips[0], out)  # un solo clip: marca de respaldo directa
        else:
            stitch(clips, out, mode="xfade", fade=FADE_S)  # incluye watermark garantizado
    if not has_watermark(out):
        out.unlink(missing_ok=True)
        raise MediaError("La demo no quedó marcada «AI generated»; se descarta")
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0] if __doc__ else "")
    ap.add_argument("--persona-dir", type=Path, default=DEFAULT_PERSONA,
                    help="carpeta persona/ (usa referencias/ y escribe en demo/)")
    ap.add_argument("--style", choices=["natural", "classic"], default="natural",
                    help="natural: cámara sutil, grano fino, color natural (por defecto)")
    ap.add_argument("--out-name", default=None, help="nombre del mp4 dentro de persona/demo/")
    args = ap.parse_args(argv)
    name = args.out_name or ("demo_reel_natural.mp4" if args.style == "natural"
                             else "demo_reel.mp4")
    try:
        out = build_reel(args.persona_dir, name, args.style)
    except MediaError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    print(f"Demo generada: {out} (pendiente de revisión humana; no está en approved/)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
