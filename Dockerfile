FROM python:3.11-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PORT=8000
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt \
    && apt-get update \
    && apt-get install -y --no-install-recommends gosu \
    && rm -rf /var/lib/apt/lists/*
COPY app.py .
COPY static ./static
RUN useradd --create-home --uid 10001 astrion
EXPOSE 8000
CMD ["sh", "-c", "mkdir -p /var/data && chown -R astrion:astrion /var/data && exec gosu astrion uvicorn app:app --host 0.0.0.0 --port ${PORT:-8000}"]
