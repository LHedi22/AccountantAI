# Opens uploaded files and reads them. In compose.yaml it has no way to the internet, because a file may be hostile.
FROM python:3.13-slim
WORKDIR /app
RUN apt-get update && apt-get install -y --no-install-recommends libgl1 libglib2.0-0 && rm -rf /var/lib/apt/lists/*
RUN pip install --no-cache-dir uv==0.11.32
COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-dev --group readers
COPY core core
COPY storage storage
COPY workers workers
RUN mkdir /files && chown nobody /files
ENV PATH=/app/.venv/bin:$PATH PYTHONUNBUFFERED=1
USER nobody
ENTRYPOINT ["python", "-m", "workers.workflow"]
