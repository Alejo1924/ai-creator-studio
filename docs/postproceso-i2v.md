# Post-proceso del clip I2V real (MH-296)

Listo para aplicarse cuando exista el clip I2V (Wan). Sin RunPod ni gasto: solo ffmpeg local.

Pasos fijos (`core/media/postprocess.py`): recorte 9:16 sin deformar y escala a 1080x1920
→ watermark «AI generated» de respaldo (siempre, tras el recorte; no hay opción para omitirlo)
→ verificación con `has_watermark` (si falta, se descarta la salida) → póster JPG y manifiesto
JSON (sha256 del origen, duración, `watermark_applied`).

La salida es una **muestra de revisión**: no es un asset `approved`, no va a `approved/` (se
rechaza esa ruta) y no se publica sin revisión humana (§7.4).

```powershell
python tools/postprocess_i2v.py `
  /ruta/al/clip_i2v.mp4 `
  --out-dir /data/proyectos/ai-creator-studio/persona/demo `
  --focus-x 0.5 `
  --max-seconds 6
```

`--focus-x/--focus-y` (0..1) eligen la zona del recorte para mantener el rostro en cuadro.
Salida: `i2v_sample.mp4`, `i2v_sample_poster.jpg`, `i2v_sample.json`.
