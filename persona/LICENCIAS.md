# Licencias del personaje (MH-189)

Estado a 2026-12-20, leído en fuentes públicas por búsqueda web. **No es asesoría legal**; confirmar en los textos oficiales antes de monetizar.

## Modelo: FLUX.1 [schnell]
- **Verificado (model card de black-forest-labs/FLUX.1-schnell):** licencia **Apache-2.0**; la tarjeta indica uso personal, científico y **comercial**. El modelo no puede usarse de forma que infrinja leyes aplicables.
- **No verificado:** si BFL reclama derechos sobre las imágenes generadas (la tarjeta no lo menciona) ni la elegibilidad de derechos de autor de imágenes de IA en Ecuador. Un hilo de la comunidad de Hugging Face solo responde que Apache-2.0 permite uso comercial (respuesta no oficial).
- **Ojo:** FLUX.1 [dev] (el del SPEC para el LoRA) tiene licencia **no comercial** para el modelo; consultar con el dueño antes de usarlo en producción (ver `training/DATASET.md`). Esta ficha usa solo schnell.
- Fuente: https://huggingface.co/black-forest-labs/FLUX.1-schnell

## Servicios gratuitos candidatos (sin cuenta)
| Servicio | Lo verificado | Lo NO verificado |
|---|---|---|
| Pollinations (`image.pollinations.ai`, modelo `flux`) | Código MIT; endpoint anónimo históricamente con límite (~1 petición/15 s) y posible marca; el gateway nuevo `gen.pollinations.ai` pide API key (fuentes secundarias) | Términos de servicio oficiales y licencia de las salidas; que `flux` sea exactamente schnell; que funcione desde el VPS |
| Space de Hugging Face (ZeroGPU) | Anónimos con cuota de GPU muy baja (~2 min/día según un blog de HF; las fuentes discrepan) | Términos específicos del Space de FLUX.1-schnell y su API; que acepte llamadas programáticas anónimas |

**Conclusión provisional:** ninguno de los dos está confirmado para uso comercial. Hasta leer sus términos oficiales, las imágenes se tratan como **material de diseño interno del personaje**, no como assets publicables. Los assets finales se generan con el pipeline del sistema (ComfyUI + FLUX + LoRA propio) y pasan por Gate, watermark y revisión humana.

## Reglas
- Solo se envía al servicio el prompt del personaje (sin credenciales ni datos privados).
- Todo resultado lleva «AI generated» y se registra en `persona/manifest.json`.
- Nada de esto se publica sin acción explícita de un revisor humano.
