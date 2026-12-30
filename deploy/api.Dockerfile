FROM python:3.13-slim
WORKDIR /app
RUN pip install --no-cache-dir uv==0.11.32
COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-dev
COPY core core
COPY db db
COPY api api
COPY storage storage
COPY evaluation/demo/reference.json demo/reference.json
RUN mkdir /files && chown nobody /files
ENV PATH=/app/.venv/bin:$PATH PYTHONUNBUFFERED=1
USER nobody
CMD ["uvicorn", "--factory", "api.main:from_env", "--host", "0.0.0.0", "--port", "8000"]
