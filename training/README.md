# Entrenamiento del LoRA del personaje (hito 4)

## Dataset
- 20-40 imágenes **generadas por el propio sistema** (SFW), mismo personaje ficticio, adulto aparente (>= 25).
- Nunca fotos de personas reales ni de terceros (sección 7.2).
- Un `.txt` de caption por imagen que empiece con el trigger `pers0na_ai`.
- Variedad de ángulos, luz y vestuario; la revisión humana descarta todo lo que parezca menor.

## Ejecución (PowerShell)
```powershell
python run.py `
  /workspace/config/lora_persona.yaml
```

El `.safetensors` resultante va al network volume de RunPod y su ruta se registra en `personas.lora_path`.
