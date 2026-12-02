FROM python:3.11-slim

# Node is only needed for the optional Context7 docs tools (ENABLE_DOCS_TOOLS=true).
# Build with:  --build-arg INSTALL_NODE=true
ARG INSTALL_NODE=false
RUN if [ "$INSTALL_NODE" = "true" ]; then apt-get update && apt-get install -y --no-install-recommends nodejs npm && rm -rf /var/lib/apt/lists/*; fi

RUN pip install --no-cache-dir uv
WORKDIR /app
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project
COPY . .

# Never run as root inside the container.
RUN useradd --create-home app && chown -R app:app /app
USER app
ENV PATH="/app/.venv/bin:$PATH" PYTHONUNBUFFERED=1 ENVIRONMENT=production

# One worker on purpose: run progress is kept in memory. Railway injects $PORT.
CMD ["sh", "-c", "uvicorn main:app --host 0.0.0.0 --port ${PORT:-8000} --proxy-headers"]
