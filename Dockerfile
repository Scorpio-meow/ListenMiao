FROM ghcr.io/astral-sh/uv:0.13.6@sha256:af22a52f5eafef3d78e551599d405c02df61919d18028f0cea8eda93bc9986d0 AS uv

FROM python:3.12-slim-trixie@sha256:d348349087e79cfc52b4a3eda389c62ff9cee8f71f01cafb9e0f4e3e7eb70c14

COPY --from=uv /uv /usr/local/bin/uv

ARG TORCH_GROUP
RUN test -n "$TORCH_GROUP" || (echo "必須以 --build-arg TORCH_GROUP=cpu、cu130 或 rocm72 指定 PyTorch 版本" >&2 && exit 1)

ENV PYTHONUNBUFFERED=1 \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PROJECT_ENVIRONMENT=/opt/venv \
    PATH=/opt/venv/bin:$PATH

RUN apt-get update     && apt-get install -y --no-install-recommends fonts-noto-cjk     && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY pyproject.toml uv.lock ./
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-dev --no-default-groups --group "$TORCH_GROUP"

COPY app ./app
COPY static ./static
COPY skills/listenmiao/scripts/listenmiao.py ./skills/listenmiao/scripts/
COPY CHANGELOG.md ./

RUN useradd --create-home --uid 10001 asr \
    && mkdir -p /data \
    && chown asr:asr /data
USER asr

CMD ["python", "-m", "app"]
