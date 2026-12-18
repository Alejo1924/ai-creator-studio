# Dataset del LoRA del personaje

Reglas (sección 7, no negociables):
1. **Solo imágenes generadas por el propio sistema.** Nunca fotos de personas reales ni de terceros; sin face swap ni referencias de rostros ajenos.
2. Personaje **ficticio y claramente adulto** (`apparent_age_min >= 25`). El revisor humano descarta cualquier imagen que pueda parecer menor.
3. Todo el dataset es **SFW** y neutro.
4. Se entrena con las imágenes **sin** marca de agua (versión previa al nodo de watermark) para no aprenderla; la marca se aplica después en el workflow de generación final.

## Preparación
- Plan de las 20 imágenes de prueba: `dataset_plan.yaml` (primeras 20; ampliar a 30-40 después).
- Generar con `image_sfw_v1` (sin LoRA), semilla fija por imagen; registrar prompt/seed/modelo en `audit_log`.
- Resolución de origen 1024x1024 o mayor; ai-toolkit hace el bucketing (`resolution: [512, 768, 1024]`).
- Un `.txt` por imagen, empezando por `pers0na_ai,` seguido de la descripción neutra (plano, ángulo, luz, ropa).
- Aprobación del revisor por imagen antes de copiar al volumen: `/workspace/dataset/persona_v1`.

## Entrenamiento (PowerShell)
```powershell
python run.py `
  /workspace/config/lora_persona.yaml
```

## Criterio de aceptación
Las muestras generadas con el LoRA (20 prompts de prueba) mantienen rasgos coherentes del mismo personaje; el revisor las aprueba. El `.safetensors` se guarda en el network volume y su ruta en `personas.lora_path`.
