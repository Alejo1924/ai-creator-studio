# MH-316 — Propuesta de calidad del Paso 1 (borrosa y sobresaturada)

Solo propuesta y workflow nuevo `image_sfw_step1_v2`. No se ha hecho ninguna prueba en GPU ni
se ha cambiado `step1.py` (sigue usando `v1`). Sección 7 intacta: el nodo de marca, el Gate y la
verificación de marca no cambian.

## Diagnóstico (v1)

| Parámetro v1 | Problema | Fundamento |
|---|---|---|
| `KSampler.cfg = 3.5` | **Causa probable de la sobresaturación/«quemado».** | FLUX.1-dev está destilado en guidance: el guidance va en el nodo `FluxGuidance` y el `cfg` del KSampler debe ser 1.0. Con cfg > 1 se activa la guía clásica (doble pasada con el negativo) encima del guidance destilado: colores duros, contraste alto, piel plástica, y el doble de tiempo de GPU. |
| Prompt negativo | Con cfg = 1.0 no se usa; con cfg 3.5 empuja la imagen de forma impredecible. | FLUX no está entrenado con negativos; se corrigen con el positivo. |
| 768×1344 (1,03 MP) | Poca resolución para «poros y textura»: aspecto blando. | FLUX rinde bien entre 1 y 2 MP. |
| Estilo: «shallow depth of field», «slight film grain», «smartphone photo» | Empujan al desenfoque y al grano. | Hay que pedir foco nítido en el sujeto. |
| Token `pers0na_ai` sin LoRA | Palabra sin significado en el Paso 1; ruido. | El LoRA aún no existe (tramo C). |

## Parámetros propuestos (v2)

- `FluxGuidance.guidance = 2.6` (v1 efectivo ≈ 3.5). Rango a probar: 2.2–3.0. Más bajo = más natural y menos saturado.
- `KSampler.cfg = 1.0`; `steps = 30`; `euler` + `simple` (combinación de referencia para FLUX).
- Resolución `864×1536` (9:16 exacto, 1,33 MP, múltiplos de 16).
- Negativo: se mantiene el nodo (el KSampler lo exige) pero no tiene efecto con cfg 1.0; no depender de él.
- Descriptor/estilo (`core/prompts/ariana_images.yaml`, **no modificado aquí**): sugerencia para el siguiente paso, con revisión de studio-personaje: quitar `pers0na_ai` mientras no haya LoRA; cambiar `shallow depth of field` por `sharp focus on the subject, background slightly soft`; quitar `slight film grain`; añadir `natural colors, neutral white balance`. Debe seguir pasando el Gate (adulta, SFW).

## Prueba mínima propuesta (necesita aprobación)

Cuadrícula A/B con la misma semilla y el mismo prompt en un solo pod: v1 vs v2 con guidance
2.2 / 2.6 / 3.0 (4 imágenes, ~30 pasos, 1,3 MP). Con ~0,9 USD/h y unos 20–30 s por imagen más el
arranque del pod, el costo estimado es ≈ 0,30–0,50 USD (el arranque domina). Se ejecutaría con
`--cap-usd` ≤ 0,50 y el tope que quede en el libro de gasto, avisando antes a Jarvis. Hoy `step1`
genera una sola imagen por ejecución: para la cuadrícula hace falta soporte de varias variantes
(pendiente, tarjeta aparte).

## Estado

- `workflows/image_sfw_step1_v2.json` creado y validado por test (marca presente, sin face swap).
- `step1.py` sin cambios hasta que el dueño/Jarvis aprueben la prueba.
