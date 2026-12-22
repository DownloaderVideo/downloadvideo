# Imagem da API do DownloadVideo com Python + FFmpeg (necessário para MP3 e MP4 com áudio).
FROM python:3.12-slim

RUN apt-get update \
    && apt-get install -y --no-install-recommends ffmpeg ca-certificates \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY app.py .
RUN useradd --create-home appuser
USER appuser

ENV PYTHONUNBUFFERED=1 PORT=10000
EXPOSE 10000
# O Render define $PORT; o padrão 10000 é o que ele usa para serviços Docker.
# --no-access-log: o servidor não registra o IP dos visitantes nos logs.
CMD ["sh", "-c", "uvicorn app:app --host 0.0.0.0 --port ${PORT} --proxy-headers --forwarded-allow-ips='*' --no-access-log"]
