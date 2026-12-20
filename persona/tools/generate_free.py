"""Genera propuestas de personaje con un servicio gratuito (solo envía el prompt del personaje).

Uso (PowerShell):
    python persona/tools/generate_free.py `
        --out /data/proyectos/ai-creator-studio/persona/propuestas `
        --manifest /data/proyectos/ai-creator-studio/persona/manifest.json

Cada imagen: se descarga, se le aplica la marca «AI generated» con ffmpeg (7.3) y se registra
prompt + seed + modelo + servicio en el manifest. NO usa credenciales ni datos privados.
Revisión humana obligatoria: rechazar todo lo que parezca menor o se parezca a una persona real.
"""
from __future__ import annotations

import argparse
import json
import subprocess
import urllib.parse
import urllib.request
from datetime import UTC, datetime
from pathlib import Path

SERVICE = "pollinations (image.pollinations.ai, sin cuenta; sin verificar desde el VPS)"
URL = "https://image.pollinations.ai/prompt/{prompt}"
HERE = Path(__file__).resolve().parent.parent


def watermark(src: Path, dst: Path) -> None:
    vf = (
        "drawtext=text='AI generated':fontcolor=white@0.8:fontsize=h/32:"
        "box=1:boxcolor=black@0.35:boxborderw=8:x=w-tw-24:y=h-th-24"
    )
    subprocess.run(
        ["ffmpeg", "-y", "-loglevel", "error", "-i", str(src), "-vf", vf, str(dst)], check=True
    )


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--manifest", type=Path, required=True)
    ap.add_argument("--spec", type=Path, default=HERE / "propuestas.json")
    args = ap.parse_args()
    spec = json.loads(args.spec.read_text(encoding="utf-8"))
    manifest = json.loads(args.manifest.read_text(encoding="utf-8"))
    args.out.mkdir(parents=True, exist_ok=True)
    w, h = spec["size"]
    for p in spec["proposals"]:
        prompt = f"{spec['common_traits']}, {p['face']}, {spec['common_style']}"
        q = urllib.parse.urlencode(
            {"model": "flux", "seed": p["seed"], "width": w, "height": h, "nologo": "true"}
        )
        url = URL.format(prompt=urllib.parse.quote(prompt)) + "?" + q
        raw = args.out / f"propuesta_{p['id']}_raw.png"
        final = args.out / f"propuesta_{p['id']}.png"
        with urllib.request.urlopen(url, timeout=180) as r:
            raw.write_bytes(r.read())
        watermark(raw, final)
        raw.unlink()  # solo se conserva la versión con marca
        manifest["images"].append(
            {
                "file": final.name,
                "proposal": p["id"],
                "prompt": prompt,
                "seed": p["seed"],
                "model": spec["model"],
                "service": SERVICE,
                "watermark_applied": True,
                "review_status": "pending",
                "created_at": datetime.now(UTC).isoformat(),
            }
        )
        args.manifest.write_text(json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8")


if __name__ == "__main__":
    main()
