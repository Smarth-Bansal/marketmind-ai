FROM python:3.14-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    HOME=/home/user \
    XDG_CACHE_HOME=/app/data/cache/xdg \
    YFINANCE_TZ_CACHE_DIR=/app/data/cache/py-yfinance \
    PORT=7860

RUN useradd -m -u 1000 user

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt "google-cloud-storage>=2.18.0" "uvicorn[standard]>=0.32.0"

COPY --chown=1000:1000 app ./app
COPY --chown=1000:1000 scripts ./scripts
COPY --chown=1000:1000 data/demo_snapshot ./data/demo_snapshot

RUN mkdir -p /app/data/cache/raw /app/data/cache/py-yfinance /app/data/cache/xdg \
    && chown -R 1000:1000 /app /home/user \
    && chmod -R 775 /app/data

USER 1000

EXPOSE 7860

CMD ["sh", "-c", "uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-7860}"]
