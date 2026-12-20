# ComfyUI para RunPod. Los modelos NO van en la imagen: se montan desde un network volume.
FROM runpod/pytorch:2.4.0-py3.11-cuda12.4.1-devel-ubuntu22.04

ARG COMFYUI_REF=master
ENV PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 COMFYUI_DIR=/opt/ComfyUI

RUN apt-get update \
    && apt-get install -y --no-install-recommends git ffmpeg \
    && rm -rf /var/lib/apt/lists/*

# Fijar COMFYUI_REF a un tag/commit concreto para builds reproducibles.
RUN git clone https://github.com/comfyanonymous/ComfyUI.git ${COMFYUI_DIR} \
    && git -C ${COMFYUI_DIR} checkout ${COMFYUI_REF} \
    && pip install -r ${COMFYUI_DIR}/requirements.txt

COPY custom_nodes.txt /tmp/custom_nodes.txt
COPY install_nodes.sh extra_model_paths.yaml start.sh /opt/
RUN chmod +x /opt/install_nodes.sh /opt/start.sh \
    && /opt/install_nodes.sh /tmp/custom_nodes.txt ${COMFYUI_DIR}/custom_nodes \
    && cp /opt/extra_model_paths.yaml ${COMFYUI_DIR}/extra_model_paths.yaml

EXPOSE 8188
CMD ["/opt/start.sh"]
