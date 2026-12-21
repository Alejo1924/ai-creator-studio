# Decisión: etiquetado de IA y watermark (MH-220)

Estado: **propuesta de studio-compliance, pendiente de revisión de studio-arquitectura y de la decisión del dueño.**
Base: SPEC sección 7, req. 3 (etiqueta de IA obligatoria), 4 (revisión humana), 6 (perfil público SFW) y 8 (privacidad).
Solicitud: el dueño quiere imágenes de trabajo y vistas previas sin marca de agua.

## 1. Respuesta corta

**No hay forma segura de generar, guardar o mostrar desde el sistema imágenes sin la marca «AI generated» sin crear un modo para saltarse el req. 3.** El SPEC prohíbe expresamente ese modo (también «temporal» o «solo para pruebas»). Por eso:

- **No se implementa ningún «borrador sin marca».** Nadie toca el flujo del watermark.
- Se propone una alternativa que cubre la necesidad real (ver bien la imagen de trabajo) sin quitar la marca: marca **discreta** dentro de límites fijos y vistas previas derivadas del asset ya marcado (sección 4).
- El único caso donde una imagen puede existir sin marca visible es el **dataset de entrenamiento del LoRA** (no es un asset final), y solo bajo las condiciones de la sección 5 y con decisión de arquitectura.

## 2. Qué se mantiene (no cambia)

1. **Todo asset final o publicable lleva la marca visible «AI generated»**, aplicada dentro del workflow (nodo `AIGeneratedWatermark`) y, si falta, con el respaldo ffmpeg de `core/media`.
2. `validate_workflow` sigue exigiendo el nodo de watermark conectado a la generación, texto fijo, `opacity` en [0.3, 1], `position` de una lista cerrada, y que todo nodo de guardado lo tenga aguas arriba. No existe workflow ni parámetro que lo omita.
3. El worker **no confía en el flag del workflow**: verifica la marca real (`has_watermark`) y `watermark_applied` es lo verificado.
4. Un asset con `watermark_applied != true` **no puede pasar a `approved`**: lo impiden la API (409 `watermark_missing`) y el trigger de la base de datos.
5. Nada pasa a `approved/` ni se publica sin la acción explícita de un revisor humano en el panel (req. 4). No hay publicación automática.
6. Los assets se generan con el workflow normal; ninguna ruta de código, bandera, variable de entorno ni parámetro desactiva la marca. La guarda estática `tests/guards/test_section7_static.py` falla si aparece una (ver sección 6).

## 3. Por qué no un modo «borrador sin marca»

- Es exactamente «un modo para saltarse el req. 3»: la diferencia entre un borrador y un asset final sería una bandera, y una imagen sin marca es publicable por cualquiera que la descargue, la capture o la reciba por error (panel, URL prefirmada, aviso, copia local).
- Una vista previa sin marca guardada en R2 o servida por la API es una **imagen sin etiqueta fuera del control de la revisión humana**.
- «Solo se ve en el panel» no es verificable: el navegador puede guardarla. Y para ver la imagen, el revisor no necesita que no tenga marca.
- Un borrador sin marca sería un asset sin `watermark_applied=true`: o bien rompe el trigger de la BD, o exige excepciones en él (debilitar la defensa en profundidad).

## 4. Alternativa propuesta: marca discreta y previews derivadas

El problema real es que la marca estorba para juzgar la imagen. Se resuelve sin quitarla:

1. **Estilo discreto fijo** (decisión del dueño dentro de límites que valida el código): esquina inferior (`bottom_right` o `bottom_left`), texto pequeño (altura de texto entre el 2 % y el 4 % del alto de la imagen), `opacity` entre 0,3 y 0,6, sombra suave para legibilidad. Cambia solo la configuración del nodo/respaldo, nunca la obligación. Se añade a `validate_workflow` un tamaño mínimo, con test, para que «discreta» no pueda llegar a «invisible».
2. **Vistas previas y miniaturas derivadas del asset ya marcado** (reducción de tamaño): la marca se conserva en la esquina, lejos del rostro. Ninguna preview se genera desde un intermedio sin marca. El zoom, la ampliación 1:1 y el recorte de la zona de interés son **solo visuales en el navegador** sobre el asset ya marcado. Todo derivado que genere el servidor (miniatura, recorte) debe llevar la marca (se reaplica) y pasar por `has_watermark`; no existe endpoint que devuelva versiones sin marca (test de la sección 6).
3. **Panel**: botón de ampliar/comparar sobre el asset marcado; la marca en la esquina no tapa rostro ni cuerpo. Sin descarga sin marca.
4. **Durante la generación**: las previsualizaciones de la interfaz de ComfyUI en un pod o equipo propio no son assets del sistema y no se exportan; los nodos `PreviewImage`/`SaveImageWebsocket` siguen fuera de la lista permitida (el sistema nunca envía workflows que los usen).

Con esto, el dueño ve imágenes de trabajo claras y el sistema sigue cumpliendo el req. 3 sin excepciones.

## 5. Dataset de entrenamiento: DECISIÓN DE ARQUITECTURA (revisada)

**No se crea ningún estado ni uso `training_dataset` sin marca.** El dataset se entrena con imágenes marcadas (como MH-132). El riesgo de que el LoRA aprenda la marca se mitiga con variedad, posición y tamaño de la marca, no quitándola: una clase de imágenes sin etiqueta dentro de la plataforma es la excepción que 7.3 no admite. Lo que sigue es solo el análisis y **no es un camino aprobado**: solo podría considerarse con decisión escrita del dueño, un ADR y todas las condiciones; no se implementa antes.

El LoRA puede aprender la marca y repetirla en las salidas. Las imágenes del dataset **no son assets finales** y nunca se publican. Solo se aceptaría un dataset sin marca visible si se cumplen **todas**:

1. Modelado explícito en BD (p. ej. `intended_use='training_dataset'`) con trigger que **prohíbe** `approved`, publicación y URLs de vista pública; nunca comparte tabla/estado con los assets publicables.
2. Prefijo/bucket privado propio; nunca sale del volumen de entrenamiento; no se sirve por la API pública ni se envía a servicios externos.
3. Aprobación «para dataset» por revisor humano, registrada en `audit_log` (prompt, seed, modelo, backend, revisor).
4. Etiquetado por **metadatos** de IA (sección 7, punto 4) en cada archivo.
5. Las imágenes finales generadas con el LoRA siguen llevando la marca obligatoria; hay un test que lo verifica de extremo a extremo.
6. Decisión escrita de studio-arquitectura y del dueño (cambia el esquema). Mientras no exista, el dataset se entrena con las imágenes marcadas (MH-132); si el LoRA aprende la marca, se mitiga con más variedad o con una marca más pequeña, no quitándola.

## 6. Salvaguardas verificables (tests y guardas)

- `tests/guards/test_section7_static.py`: añadir a la expresión de bypass los patrones `draft`/`preview`/`clean`/`nomark` combinados con `watermark`, y una guarda de que `ALLOWED_CLASSES` solo contiene `AIGeneratedWatermark` como único camino al guardado.
- Test de que ningún workflow de `workflows/*.json` se carga sin el nodo de watermark y de que el nodo no admite `params`.
- Test de BD: un asset con `watermark_applied=false` no puede pasar a `approved` (ya existe); añadir el caso «asset marcado como borrador no existe» (no hay estado `draft` en `assets`).
- Test de la API: no existe endpoint que devuelva una imagen distinta de la almacenada (sin recortes sin marca ni versiones «limpias»).
- Test de `validate_workflow`: tamaño mínimo de texto de la marca (alto ≥ 2 %) y `opacity` ≥ 0,3.

## 7. Etiquetado de IA en lo publicado

La publicación es siempre manual por un revisor (req. 4). Cada pieza publicada cumple **todas** estas capas:

1. **Marca visible «AI generated»** dentro de la imagen/vídeo (req. 3).
2. **Metadatos del archivo**: IPTC/XMP `DigitalSourceType = trainedAlgorithmicMedia` (y credenciales de contenido C2PA si el proveedor de herramientas lo permite) en cada exportación. Tarea de `core/media`; los metadatos complementan la marca, no la sustituyen.
3. **Texto**: en la descripción de la publicación («Personaje virtual generado con IA») y en la bio del perfil («Personaje ficticio 100 % generado con IA»).
4. **Etiqueta nativa de la red**, activada por el revisor al publicar:
   - **Instagram:** interruptor/etiqueta de contenido con IA («AI info»/«Made with AI», según la versión de la app) y nota en la descripción.
   - **TikTok:** interruptor de «contenido generado por IA» al subir el vídeo, más la marca visible.
   - **Fanvue:** indicar en el perfil y en cada publicación que el personaje es generado con IA y seguir su política vigente para creadores con IA; solo con el contenido que corresponde a perfil público (SFW, req. 6).
   Los nombres y requisitos exactos de cada plataforma cambian: **el revisor verifica la política oficial vigente antes de publicar** y la lista de comprobación del panel lo recuerda. Este documento no copia texto de políticas externas.
5. **Lista de comprobación del panel** al aprobar: marca visible presente (`watermark_applied=true` verificado), personaje claramente adulto, destino coherente con la clasificación (perfil público/Instagram/TikTok solo SFW) y «etiqueta de IA de la red activada al publicar».

## 8. Qué pide cada tarjeta relacionada

- **MH-218 (Wan I2V):** el vídeo final lleva la marca (nodo en el workflow + respaldo `core/media`); entrada solo con `approved_inputs` desde BD; la decisión de esta nota no cambia nada (no hay vídeo de trabajo sin marca).
- **MH-219 (plan del LoRA):** el dataset se rige por la sección 5; hasta decisión de arquitectura y del dueño, con marca.
- **Configuración del estilo de marca (sección 4.1):** tarjeta nueva en `core/media`/workflows con revisión de compliance y arquitectura.
