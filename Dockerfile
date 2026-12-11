FROM python:3.13-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    CHROME_BIN=/usr/bin/chromium \
    CHROMEDRIVER_PATH=/usr/bin/chromedriver \
    CHROME_NO_SANDBOX=1 \
    DATA_DIR=/data \
    TZ=Europe/Moscow

# Chromium и chromedriver из одного репозитория Debian: версии всегда совпадают.
# xvfb, x11vnc, novnc нужны только для режима VNC=1 (видимый браузер).
RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        chromium chromium-driver fonts-liberation \
        xvfb x11vnc novnc websockify \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY main.py ./
COPY app ./app
COPY docker/entrypoint.sh /entrypoint.sh
RUN sed -i 's/\r$//' /entrypoint.sh && chmod +x /entrypoint.sh \
    && mkdir -p /data

VOLUME /data
EXPOSE 6080
ENTRYPOINT ["/entrypoint.sh"]
CMD ["python", "main.py"]
