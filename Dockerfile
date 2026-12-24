FROM ghcr.io/astral-sh/uv:0.14.0@sha256:63f073253f2826c7776cfd6072c08003422c4ada0ed87c7edc734ad2358f2c7f AS uv

FROM python:3.12-slim-trixie@sha256:df5f432ededef71dda688441d1e57f631b2427541ac6cce5cf65da41745d3f76

ARG TORCH_GROUP
RUN test -n "$TORCH_GROUP" || (echo "必須以 --build-arg TORCH_GROUP=cpu、cu130 或 rocm72 指定 PyTorch 版本" >&2 && exit 1)

ENV PYTHONUNBUFFERED=1 \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PROJECT_ENVIRONMENT=/opt/venv \
    PATH=/opt/venv/bin:$PATH

RUN apt-get update \
    && apt-get upgrade -y \
    && apt-get install -y --no-install-recommends fonts-noto-cjk libatomic1 \
    && rm -rf /var/lib/apt/lists/* \
    && pip uninstall -y --root-user-action=ignore pip

WORKDIR /app

COPY pyproject.toml uv.lock ./
RUN --mount=from=uv,source=/uv,target=/usr/local/bin/uv \
    --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-dev --no-default-groups --group "$TORCH_GROUP"

COPY app ./app
COPY static ./static
COPY skills/listenmiao/scripts/listenmiao.py ./skills/listenmiao/scripts/
COPY CHANGELOG.md ./

RUN useradd --create-home --uid 10001 asr \
    && mkdir -p /data \
    && chown asr:asr /data
USER asr

RUN OPENVINO_TELEMETRY_OPTOUT=1 python -c "import torch; from optimum.intel import OVModelForSpeechSeq2Seq"

CMD ["python", "-m", "app"]
