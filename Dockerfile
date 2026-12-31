FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 PIP_NO_CACHE_DIR=1
WORKDIR /app

COPY requirements.txt ./
RUN pip install --upgrade pip && pip install -r requirements.txt

COPY app.py companions.py config.py handlers.py logging_utils.py sheets.py ./
COPY companion_art ./companion_art

RUN useradd --system --uid 10001 --no-create-home appuser
USER appuser

# Cloud Run sets PORT. The webhook is registered by scripts/set_webhook.py, not here.
CMD ["sh", "-c", "exec uvicorn --factory app:create_app --host 0.0.0.0 --port ${PORT:-8080}"]
