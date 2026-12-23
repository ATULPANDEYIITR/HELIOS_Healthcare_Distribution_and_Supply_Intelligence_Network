FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    HELIOS_DB_PATH=/data/helios.db

WORKDIR /app
COPY pyproject.toml README.md ./
COPY helios ./helios
RUN python -m pip install --no-cache-dir . \
    && useradd --uid 10001 --create-home --shell /usr/sbin/nologin helios \
    && mkdir -p /data \
    && chown -R helios:helios /app /data

USER helios
VOLUME ["/data"]
ENTRYPOINT ["python", "-m", "helios", "--db", "/data/helios.db"]
CMD ["--help"]
