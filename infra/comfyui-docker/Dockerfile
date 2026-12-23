# ComfyUI para RunPod con ComfyUI y dependencias YA instalados en la imagen.
# Los modelos NO van en la imagen: se montan desde un network volume (ver docs/imagen-comfyui.md).
# Contexto de build = RAÍZ del repo: docker build -f infra/comfyui-docker/Dockerfile .
# Base: torch 2.8.0 + CUDA 12.8.1 + Python 3.11 (ComfyUI v0.49.0 exige torch >= 2.6: comfy_kitchen usa
# torch.library.custom_op con list[int]). Fijada por tag Y por digest amd64 (verificados en Docker Hub).
# Soporta Ada (sm_89, RTX 4090). Exige driver NVIDIA del host con CUDA >= 12.8 (ver docs/imagen-comfyui.md).
FROM runpod/pytorch:2.8.0-py3.11-cuda12.8.1-cudnn-devel-ubuntu22.04@sha256:cb154fcca15d1d6ce858cfa672b76505e30861ef981d28ec94bd44168767d853

# Siempre un tag/commit concreto (nada de master). Debe incluir WanImageToVideo, CreateVideo y SaveVideo.
ARG COMFYUI_REF=v0.49.0
ENV PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 COMFYUI_DIR=/opt/ComfyUI PORT=8188

RUN apt-get update \
    && apt-get install -y --no-install-recommends git ffmpeg curl ca-certificates \
    && rm -rf /var/lib/apt/lists/*

COPY infra/comfyui-docker/constraints.txt /tmp/constraints.txt
RUN git clone https://github.com/comfyanonymous/ComfyUI.git ${COMFYUI_DIR} \
    && git -C ${COMFYUI_DIR} checkout ${COMFYUI_REF} \
    && pip install -c /tmp/constraints.txt -r ${COMFYUI_DIR}/requirements.txt \
    && pip install -c /tmp/constraints.txt "httpcore>=1.0.9" "h11>=0.16" \
    && (pip check || true)

COPY infra/comfyui-docker/custom_nodes.txt /tmp/custom_nodes.txt
COPY infra/comfyui-docker/install_nodes.sh infra/comfyui-docker/start.sh /opt/
RUN chmod +x /opt/install_nodes.sh /opt/start.sh \
    && /opt/install_nodes.sh /tmp/custom_nodes.txt ${COMFYUI_DIR}/custom_nodes

# Nodo propio de watermark «AI generated» (sección 7.3). Si la carpeta no existe, el build FALLA:
# no se publica una imagen sin la marca dentro del workflow.
COPY workflows/comfy_nodes/ai_generated_watermark ${COMFYUI_DIR}/custom_nodes/ai_generated_watermark
RUN test -f ${COMFYUI_DIR}/custom_nodes/ai_generated_watermark/__init__.py

# La imagen debe poder importar ComfyUI (falla el build si faltan dependencias).
RUN cd ${COMFYUI_DIR} \
    && PY="$(command -v python || command -v python3)" \
    && "$PY" -c "import torch, PIL, numpy, aiohttp, yaml; \
v = tuple(int(x) for x in torch.__version__.split('+')[0].split('.')[:2]); \
assert v >= (2, 6), 'torch demasiado viejo para ComfyUI: ' + torch.__version__; \
print('deps OK, torch', torch.__version__)"

# Directorio de trabajo = ComfyUI: `docker run IMAGEN python main.py ...` (prueba de humo del
# workflow de publicación) necesita encontrar main.py.
WORKDIR ${COMFYUI_DIR}

EXPOSE 8188
# ComfyUI tarda en cargar; start-period generoso. RunPod ignora HEALTHCHECK, pero sirve en docker/CI.
HEALTHCHECK --interval=30s --timeout=5s --start-period=180s --retries=3 \
    CMD curl -fsS "http://127.0.0.1:${PORT}/system_stats" >/dev/null || exit 1
CMD ["/opt/start.sh"]
