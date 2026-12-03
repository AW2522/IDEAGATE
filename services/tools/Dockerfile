# M5 Tool Layer: the only IdeaGate image that may reach the internet. Build from the
# repository root:
#   docker build -f services/tools/Dockerfile -t tools:<sha> .

FROM python:3.12.16-slim-trixie AS build
WORKDIR /app
# Exact versions with sha256 hashes (scripts/lock_requirements.sh). Wheels only:
# no package's setup script runs, and a tampered or unexpected package fails the build.
COPY services/tools/requirements.lock .
RUN pip install --no-cache-dir --prefix=/install --only-binary :all: --require-hashes \
    -r requirements.lock

FROM python:3.12.16-slim-trixie
RUN useradd --create-home --uid 10001 app
WORKDIR /app
COPY --from=build /install /usr/local
COPY libs/common/ideagate_common ./ideagate_common
COPY services/tools/tool_service ./tool_service
# The allow-list; on Kubernetes the `tools-config` ConfigMap is mounted over /config.
COPY config/tools.yaml /config/tools.yaml
ENV PYTHONPATH=/app \
    TOOLS_CONFIG=/config/tools.yaml \
    PYTHONUNBUFFERED=1
USER 10001
EXPOSE 8000
CMD ["uvicorn", "tool_service.main:app", "--host", "0.0.0.0", "--port", "8000"]
