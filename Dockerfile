FROM python:3.12-slim

# `make` is required so `docker compose exec api make demo` works as documented.
RUN apt-get update \
    && apt-get install -y --no-install-recommends make \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY src/ ./src/
COPY SCHEMA.md ./SCHEMA.md
COPY Makefile ./Makefile

# raw/, wiki/, and examples/ are bind-mounted at runtime (see docker-compose.yml).
RUN mkdir -p raw wiki examples

EXPOSE 8000

CMD ["uvicorn", "src.server:app", "--host", "0.0.0.0", "--port", "8000"]
