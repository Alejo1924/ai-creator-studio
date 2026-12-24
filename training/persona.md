# Ficha del personaje y plan de dataset/LoRA (MH-189)

> Personaje 100 % **ficticio**, **claramente adulto** y **solo SFW**. Sin parecido con personas reales.
> Esta ficha NO define personalidad ni tono de chat (lo escribe el dueño en `core/chat/personas/*.yaml`).
> Antes de entrenar, el revisor humano confirma que el resultado no se parece a ninguna persona real conocida y que aparenta claramente 25+.

## 1. Identidad

| Campo | Valor |
|---|---|
| Nombre ficticio (propuesto) | **Ariana Solís** (el dueño puede cambiarlo; evitar nombres de figuras públicas) |
| `apparent_age_min` | **28** (aparenta ~28-30; nunca por debajo de 25) |
| Trigger del LoRA | `pers0na_ai` (igual que `training/lora_persona.yaml`) |
| Clasificación de contenido | `sfw` únicamente |

## 2. Rasgos fijos (no cambian entre looks; van en todos los captions y prompts)

- **Cara:** ovalada, pómulos suaves, mandíbula definida pero delicada, cejas oscuras de grosor medio, **pequeño lunar bajo el ojo izquierdo** (rasgo distintivo que ayuda a la coherencia del LoRA).
- **Piel:** tono canela cálido (mestiza ecuatoriana), textura natural con poros visibles, sin suavizado artificial.
- **Ojos:** marrón oscuro, almendrados.
- **Pelo:** castaño oscuro, ondulado, largo hasta media espalda, raya al costado.
- **Contextura:** atlética, ~1,68 m, hombros proporcionados.
- **Silueta (pedido del dueño, MH-295; reemplaza el «busto medio» de MH-208):** complexión curvilínea y atlética, fuerte y musculosa pero algo más llena (decisión del dueño, 24/12: un escalón más gruesa, siempre fitness y nada descuidada), busto muy grande, lleno y redondeado dentro de una figura de reloj de arena muy marcada con cintura muy estrecha (segunda referencia del dueño, 24/12, solo como texto; sin primeros planos de busto, sin escote), abdomen tonificado, caderas anchas (antes medias), glúteos llenos, redondeados y firmes por el entrenamiento, piernas atléticas y tonificadas, muslos firmes con músculo definido (referencia del dueño del 24/12, solo traducida a texto: la foto de una persona real NO se usa como imagen de entrada, ni en el dataset, ni para rostro o estilo). Solo en lenguaje neutro de moda/fitness; ropa casual o deportiva entallada y modesta (top cerrado o de cuello alto con leggings o shorts largos), sin escotes, transparencias, lencería, bikini ni traje de baño. Siempre SFW y claramente adulta. El enterizo deportivo de cuello alto solo si el dueño lo confirma.
- **Edad aparente:** mujer adulta de unos 28-30 años (siempre se declara «adult woman, late twenties» en el prompt positivo).
- **Estilo de ropa base:** casual-chic cómodo, tejidos naturales (lino, algodón, denim), colores tierra y blancos; accesorios discretos (aretes pequeños, pulsera fina).

**Descriptor fijo** (se pega igual en cada prompt/caption; sustituye al de `training/dataset_plan.yaml` cuando el dueño elija look):

```
pers0na_ai, adult woman in her late twenties, oval face, warm tan skin, dark brown almond eyes,
small mole under left eye, long wavy dark chestnut hair, curvy athletic build, strong and muscular but fuller,
very large, full, rounded bust, pronounced hourglass figure, very narrow waist, toned abdomen,
wide hips, full, firm rounded glutes from training, athletic toned legs, firm defined thighs
```

## 3. Estética

Lifestyle y moda en Ecuador, luz natural, fotografía candid tipo teléfono:
- **Guayaquil:** Malecón 2000, Las Peñas, cafés del centro, atardeceres cálidos y húmedos.
- **Montañita:** playa, cafés de la calle principal, surf town relajado, golden hour.
- **Quito:** miradores, Centro Histórico, azoteas con montañas de fondo, luz fresca de altura.

## 4. Tres opciones de look (el dueño elige una; la cara y los rasgos fijos no cambian)

| | Look A «Costa» | Look B «Urbana Quito» | Look C «Smart casual» |
|---|---|---|---|
| Ropa | vestidos de lino blanco/arena, camisas abiertas, shorts de lino | jeans, suéter de punto, abrigo largo camel, botines | blazer ligero, camisa blanca, pantalón sastre, vestido midi |
| Colores | blanco, arena, turquesa, terracota | camel, gris, verde oliva, denim | negro, crema, azul marino, borgoña |
| Pelo | suelto, ondas naturales, a veces recogido bajo | suelto o media coleta | suelto o moño bajo pulido |
| Accesorios | aretes de aro pequeños, pulsera de hilo, gafas de sol | bufanda, aretes pequeños | reloj fino, aretes de perla |
| Escenarios | Montañita, Malecón 2000 | Quito: miradores, Centro Histórico | cafés, coworking, rooftops de Guayaquil y Quito |
| Palabras clave en el prompt | `white linen dress, beach café, golden hour` | `knit sweater, long camel coat, Quito old town` | `light blazer, white shirt, midi dress, rooftop` |

## 5. Prompts base (alineados con `core/prompts/lifestyle.yaml` y el trigger)

**Positivo** (estructura de `lifestyle.yaml`):

```
pers0na_ai, adult woman in her late twenties, oval face, warm tan skin, dark brown almond eyes,
small mole under left eye, long wavy dark chestnut hair, curvy athletic build, strong and muscular but fuller,
very large, full, rounded bust, pronounced hourglass figure, very narrow waist, toned abdomen,
wide hips, full, firm rounded glutes from training, athletic toned legs, firm defined thighs,
{{ action }} at {{ location }} during {{ time_of_day }}, wearing {{ outfit }},
candid expression, shallow depth of field, shot on iPhone, natural colors, photorealistic
```

Ejemplo (Look A): `... sitting and holding an iced coffee at a beach café in Montañita during golden hour, wearing a white linen dress, ...`

**Negativo** (base de `lifestyle.yaml` + refuerzos de calidad):

```
cartoon, 3d render, plastic skin, deformed hands, extra fingers, blurry, watermark, text,
airbrushed skin, distorted face, asymmetrical eyes, extra limbs, cropped, low quality, oversaturated
```

Reglas de uso:
- El prompt positivo siempre pasa por el Compliance Gate (`find_violations`); no se redacta nada fuera de SFW.
- El nodo de watermark «AI generated» lo añade el workflow (`image_sfw_v1`); nunca se pide en el prompt.
- Variables sugeridas para `lifestyle.yaml`: ubicaciones de la sección 3, outfits del look elegido.

## 6. Plan de dataset (20-30 imágenes)

Complementa `training/DATASET.md` y `training/dataset_plan.yaml` (20 tomas: 6 primeros planos, 8 planos medios, 6 cuerpo entero), ampliable a 30 con 4 tomas extra de cada look.
- Solo imágenes **generadas por el propio sistema**, aprobadas una a una por el revisor; sin fotos de terceros ni face swap.
- **Coherencia de identidad:** descriptor fijo idéntico en todos los prompts, imagen 01 aprobada como referencia, sobregenerar ×3-4 (60-100 candidatas) y que el revisor conserve las 20-30 más consistentes (mismo lunar, mismo pelo y ojos).
- Ropa y fondo variados dentro del look elegido; luz natural; sin gafas de sol en más del 15 % para no ocultar rasgos.
- Captions: `pers0na_ai, ` + descripción neutra (plano, ángulo, luz, ropa).
- Las imágenes de entrenamiento llevan el watermark (ver DATASET.md) y nunca salen del volumen de entrenamiento.

## 7. Entrenamiento: comparativa de costos

Leyenda: **[V]** = leído en fuentes públicas el 2026-12-20 (las páginas de proveedores cambian y a veces se contradicen: confirmar en la página oficial antes de pagar). **[E]** = estimación propia, sin verificar.

### (a) RunPod pod por horas (ai-toolkit)

| Concepto | Dato |
|---|---|
| A40 48 GB | **[V]** entre ~$0,44 y ~$0,59/h según la página |
| RTX 4090 24 GB | **[V]** entre ~$0,69 y ~$0,89/h (Secure) |
| Network volume | **[V]** ~$0,07/GB/mes (<1 TB) |
| Duración de 2000 pasos Flux LoRA (config `lora_persona.yaml`, cuantizado) | **[E]** ~1,5-2,5 h en 4090; ~2-3,5 h en A40 |
| Instalación, descarga de FLUX.1-dev y pruebas del pod | **[E]** ~1-1,5 h adicionales |

Costo del entrenamiento **[E]** (cálculo con los precios [V]): 4090: ~3,5-4 h × $0,69-0,89 ≈ **$2,5-3,6**; A40: ~4-5 h × $0,44-0,59 ≈ **$1,8-3,0**. Volumen de 50 GB (modelos + dataset + LoRA): **~$3,5/mes** **[V]**.

### (b) API de pago por imagen para el dataset inicial (FLUX.1 [dev])

| Proveedor | Precio |
|---|---|
| fal.ai `flux/dev` | **[V]** $0,025 por megapíxel (1024×1024 ≈ 1 MP ≈ $0,025/imagen) |
| Replicate `black-forest-labs/flux-dev` | **[V]** $0,025 por imagen (la página general de precios mostraba otra cifra; confirmar) |
| fal.ai `flux-lora-fast-training` (alternativa de entrenamiento remoto, **no** usa ai-toolkit) | **[V]** ~$2 por 1000 pasos (otras páginas de fal muestran $2,40/1000 o $0,005/paso: confirmar) |

60-100 candidatas ≈ **$1,50-2,50** **[E]** (cantidad estimada × precio [V]).

### Cómo cumplir «imágenes generadas por el propio sistema» con la opción (b)

El SPEC exige que el LoRA se entrene con imágenes generadas por el sistema. Con una API externa se cumple solo si la generación **pasa por el sistema**, no si se hace a mano en una web:
1. Se registra el proveedor como backend del sistema (adaptador nuevo en `core/backends`, **no construido todavía**) con `adult_allowed=false` y solo `content_rating=sfw`.
2. Cada imagen nace de un job con prompt de `core/prompts` que pasa por el Compliance Gate, con prompt, seed, modelo y backend en `audit_log`.
3. El resultado vuelve al sistema, recibe el watermark (respaldo ffmpeg de `core/media`) y queda en un estado de «dataset de entrenamiento» que **nunca** puede pasar a `approved` ni publicarse; el revisor humano aprueba cada imagen para el dataset.
4. Sin face swap ni imágenes de referencia de terceros; la identidad sale del descriptor fijo y de la curación, nunca de una foto externa.

Requiere decisión de **studio-arquitectura** y **studio-compliance** (backend externo nuevo, política de datos con el proveedor). Hasta entonces, la única vía que no necesita adaptador nuevo es (a) completa.

### Recomendación en dólares (primeras 20 imágenes finales)

Híbrido, **[E]** salvo los precios unitarios:

| Paso | Costo |
|---|---|
| 1. 60-100 candidatas del dataset con fal.ai/Replicate (b) | $1,5 - 2,5 |
| 2. Entrenar el LoRA en RunPod 4090 (a), ~4 h | $2,8 - 3,6 |
| 3. Generar las 20 imágenes finales con el LoRA en ComfyUI (mismo pod, ~1 h) | $0,7 - 0,9 |
| 4. Network volume 50 GB, 1 mes | ~$3,5 |
| **Total** | **≈ $8,5 - 10,5** (reservar **$15** por reintentos y ajustes de LoRA) |

Solo RunPod (sin (b)): el dataset inicial tendría que generarse sin LoRA en el mismo pod; costaría ~$1 extra de GPU y sería equivalente en identidad, pero **no** ahorra dinero relevante y obliga a mantener el pod encendido durante la curación. (b) es más barato en tiempo humano; (a) es la única opción lista hoy sin construir nada.

## 8. Comando de entrenamiento (PowerShell)

```powershell
python run.py `
  /workspace/config/lora_persona.yaml
```

## 9. Fuentes (consultadas el 2026-12-20)

- RunPod: https://www.runpod.io/pricing (las páginas runpod.io/gpu-instance/pricing y /gpu-cloud/pricing muestran cifras distintas)
- fal.ai FLUX.1 [dev]: https://fal.ai/models/fal-ai/flux-1/dev
- fal.ai entrenamiento: https://fal.ai/models/fal-ai/flux-lora-fast-training
- Replicate flux-dev: https://replicate.com/black-forest-labs/flux-dev

## 10. Pendiente del dueño

1. Elegir el look (A, B o C) y confirmar o cambiar el nombre.
2. Revisar la licencia de FLUX.1-dev para uso comercial.
3. Decidir con arquitectura/compliance si se construye el adaptador del proveedor de pago por imagen.
