FROM python:3.12-slim AS base

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

ARG INSTALL_OS_PACKAGES=true
RUN if [ "$INSTALL_OS_PACKAGES" = "true" ]; then \
      apt-get update \
      && apt-get install -y --no-install-recommends fonts-dejavu-core libpq5 \
      && rm -rf /var/lib/apt/lists/*; \
    fi

WORKDIR /app
COPY requirements.txt .
RUN pip install -r requirements.txt

COPY . .
RUN useradd --create-home --uid 10001 lrrms \
    && mkdir -p /app/storage/uploads /app/storage/outputs \
    && chown -R lrrms:lrrms /app/storage \
    && chmod +x /app/entrypoint.sh
USER lrrms

EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --retries=5 \
  CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/api/v1/health').status==200 else 1)"

ENTRYPOINT ["/app/entrypoint.sh"]
