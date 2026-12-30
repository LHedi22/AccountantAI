# Asks the LLM what an expense is. It can reach the internet, so it has no uploaded file and no reader.
FROM python:3.13-slim
WORKDIR /app
RUN pip install --no-cache-dir uv==0.11.32
COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-dev --group llm
COPY core core
COPY storage storage
COPY workers workers
ENV PATH=/app/.venv/bin:$PATH PYTHONUNBUFFERED=1
USER nobody
CMD ["python", "-m", "workers.workflow", "interpret"]
