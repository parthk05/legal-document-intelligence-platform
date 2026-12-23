FROM python:3.14-slim
COPY --from=ghcr.io/astral-sh/uv:0.13.17 /uv /usr/local/bin/uv

# Tesseract (OCR, English + Hindi) and LibreOffice (DOCX -> PDF).
RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        tesseract-ocr tesseract-ocr-eng tesseract-ocr-hin libreoffice-writer-nogui \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy PATH="/app/.venv/bin:$PATH"

COPY pyproject.toml uv.lock README.md ./
RUN uv sync --frozen --no-dev --group extraction --group ml --no-install-project

COPY src ./src
COPY config ./config
COPY playbooks ./playbooks
RUN uv sync --frozen --no-dev --group extraction --group ml
