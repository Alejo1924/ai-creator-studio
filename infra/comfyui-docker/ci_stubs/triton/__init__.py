"""SOLO PARA CI SIN GPU. NO se copia a la imagen (el Dockerfile no incluye ci_stubs/).

En un runner sin GPU, `import triton` funciona pero comfy_kitchen/backends/triton/quantization.py
ejecuta @triton.autotune al importarse y triton lanza «RuntimeError: 0 active drivers», que
comfy_kitchen NO captura (solo captura ImportError). Montando este paquete delante en PYTHONPATH,
`import triton` falla con ImportError y comfy_kitchen marca ese backend como no disponible
(usa el backend eager/CPU), que es justo lo que se quiere en la prueba de humo sin GPU.
"""
raise ImportError("triton deshabilitado a propósito en CI sin GPU (infra/comfyui-docker/ci_stubs)")
