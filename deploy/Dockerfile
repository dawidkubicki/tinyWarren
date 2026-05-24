# Minimal runtime image for the tinyWarren loop.
# Note: Ollama runs separately (on the host / its own container) — point
# OLLAMA_BASE_URL at it (e.g. http://host.docker.internal:11434).
#
# Build:  docker build -f deploy/Dockerfile -t tinywarren .
# Run:    docker run --rm \
#           --env-file .env \
#           -v "$PWD/config.yaml:/app/config.yaml" \
#           -v "$PWD/data:/app/data" \
#           tinywarren run --config /app/config.yaml

FROM python:3.12-slim

WORKDIR /app
ENV PYTHONUNBUFFERED=1

COPY pyproject.toml requirements.txt README.md ./
COPY tinywarren ./tinywarren
RUN pip install --no-cache-dir -e .

ENTRYPOINT ["tinywarren"]
CMD ["run", "--config", "/app/config.yaml"]
