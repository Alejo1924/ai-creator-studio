# Demo sin costo: pieza vertical 9:16 (`tools/demo_reel.py`)

Arma con ffmpeg una pieza de 10-20 s (1080x1920) a partir de las PNG aprobadas de
`persona/referencias/`: Ken Burns suave (zoompan), transiciones xfade, texto «Demostración IA»
y watermark «AI generated» de `core/media` (obligatorio, no se puede omitir; si el resultado no
queda marcado, se descarta). Sin RunPod, sin GPU, sin costo.

- Entrada: solo `*.png` de `persona/referencias/` (máx. 6, orden alfabético). Sin imágenes de terceros.
- Salida: `persona/demo/demo_reel.mp4`. Nunca `approved/`: la pieza sigue necesitando revisión
  humana antes de cualquier uso o publicación (sección 7.4).
- Requisitos: Python 3.12, `ffmpeg` y `ffprobe` en PATH.

```powershell
python tools/demo_reel.py `
  --persona-dir /data/proyectos/ai-creator-studio/persona
```

Estilos (`--style`): `natural` (por defecto → `demo_reel_natural.mp4`) usa la foto tal cual,
sin suavizar ni retocar el rostro: cámara virtual con zoom lento, respiración y deriva mínima,
grano fino y color casi sin tocar. `classic` → `demo_reel.mp4`.
**Límite honesto:** sin mapa de profundidad no hay parallax 2.5D real; es movimiento de cámara
sobre una foto fija y puede seguir leyéndose como «foto animada». El movimiento realista del
personaje depende del I2V (Wan en RunPod). El render natural es lento (CPU, ~minutos).

Sin `--persona-dir` usa esa misma ruta por defecto. Tests: `pytest tests/media/test_demo_reel.py`.
