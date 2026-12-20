# Plantillas SFW de Ariana (MH-221)

Texto para copiar a `PERSONA.md` (lo mantiene studio-personaje; este repo no escribe fuera de sí).

## Qué hay
- `core/prompts/ariana_images.yaml`: 5 plantillas de imagen (selfie de cuarto, sentada junto a la ventana, calle, outfit del día, café) con ropa de calle y moda. Estilo: luz natural, vertical tipo celular, realismo de teléfono, poses naturales.
- `workflows/motion.yaml`: movimientos de celular (`phone_room_turn`, `phone_try_on_twirl`) y 3 bailes genéricos (`dance_easy_groove`, `dance_arm_wave`, `dance_spin_step`) para Wan I2V (3-5 s).

## Reglas
1. Ariana se genera desde cero con el descriptor fijo (MH-208) y el LoRA `pers0na_ai`; **sin face swap** y sin imágenes de terceros.
2. Solo SFW y ropa de calle/moda: nada de lencería ni ropa interior. No hay modo adulto.
3. Los bailes son **coreografías genéricas descritas con palabras** (ritmo, brazos, caderas, giros). No se copia ningún video concreto ni se usan videos de terceros como referencia.
4. Los videos parten de fotos aprobadas del sistema (`run_i2v`: regex + asset approved) y salen a `pending/` con el watermark «AI generated»; publicar exige revisor humano.
5. Los tests (`tests/comfy/test_ariana_templates.py`) pasan cada plantilla por la blocklist del Gate y rechazan términos de ropa interior, personas reales, redes/enlaces y face swap.

## Cómo añadir una plantilla
Texto neutro, descriptor idéntico, `find_violations(...) == []`, y correr los tests antes del PR.
