# Imagen única para api, worker, scheduler y panel (el comando lo define docker-compose.yml).
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1

# ffmpeg: paso de respaldo del watermark «AI generated» (sección 7.3)
RUN apt-get update \
    && apt-get install -y --no-install-recommends ffmpeg \
    && rm -rf /var/lib/apt/lists/* \
    && useradd --create-home --uid 1000 app

WORKDIR /app
COPY requirements.txt ./
RUN pip install -r requirements.txt

COPY apps ./apps
COPY core ./core
COPY db ./db
COPY workflows ./workflows

# Falla el build si la imagen no trae el código (evita contenedores en bucle por módulos ausentes).
RUN python -c "import apps.api.main, apps.worker.main, core.compliance"

USER app
EXPOSE 8000
CMD ["uvicorn", "apps.api.main:app", "--host", "0.0.0.0", "--port", "8000"]
