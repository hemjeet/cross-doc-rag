# OpenShift-compatible non-root Python 3.11 container image
FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    HOME=/tmp \
    GRADIO_TEMP_DIR=/tmp/gradio \
    MPLCONFIGDIR=/tmp/mpl \
    HF_HOME=/tmp/hf \
    PORT=8000

WORKDIR /app

# Install project dependencies first for better layer caching
COPY pyproject.toml README.md ./
COPY app ./app
COPY data ./data
COPY db ./db
COPY main.py ./

RUN pip install --upgrade pip \
    && pip install --no-cache-dir . \
    && mkdir -p /tmp/gradio /tmp/mpl /tmp/hf \
    && chgrp -R 0 /app /tmp/gradio /tmp/mpl /tmp/hf \
    && chmod -R g=u /app /tmp/gradio /tmp/mpl /tmp/hf

EXPOSE 8000

# Run as arbitrary non-root UID on OpenShift (group 0)
USER 1001

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers", "--forwarded-allow-ips=*"]
