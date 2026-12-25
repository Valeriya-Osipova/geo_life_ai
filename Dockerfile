FROM python:3.12.16-slim-bookworm@sha256:632b142d1919e68b62ff253ce73cec78dc0ea7ae7809f096f50e36311ac3d0b2

ENV UV_PROJECT_ENVIRONMENT=/opt/venv \
    UV_PYTHON_DOWNLOADS=never \
    PATH="/opt/venv/bin:$PATH" \
    PYTHONDONTWRITEBYTECODE=1
WORKDIR /workspace
RUN pip install --no-cache-dir --disable-pip-version-check uv==0.14.0
COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-install-project --no-cache
RUN sed -i 's|http://deb.debian.org|https://deb.debian.org|g' /etc/apt/sources.list.d/debian.sources \
    && apt-get update && apt-get install -y --no-install-recommends libexpat1 \
    && python -c "import osmium, rasterio, fastapi"
USER 10001:10001
CMD ["sleep", "infinity"]
