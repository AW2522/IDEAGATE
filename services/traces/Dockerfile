# M13 Traces. Build from the repository root:
#   docker build -f services/traces/Dockerfile -t traces:<sha> .

FROM python:3.12.16-slim-trixie AS build
WORKDIR /app
# Exact versions with sha256 hashes (scripts/lock_requirements.sh). Wheels only:
# no package's setup script runs, and a tampered or unexpected package fails the build.
COPY services/traces/requirements.lock .
RUN pip install --no-cache-dir --prefix=/install --only-binary :all: --require-hashes \
    -r requirements.lock

FROM python:3.12.16-slim-trixie
RUN useradd --create-home --uid 10001 app \
 && mkdir -p /data/traces && chown 10001 /data/traces
WORKDIR /app
COPY --from=build /install /usr/local
COPY libs/common/ideagate_common ./ideagate_common
COPY services/traces/trace_service ./trace_service
ENV PYTHONPATH=/app \
    TRACE_DIR=/data/traces \
    PYTHONUNBUFFERED=1
USER 10001
VOLUME /data/traces
EXPOSE 8000
CMD ["uvicorn", "trace_service.main:app", "--host", "0.0.0.0", "--port", "8000"]
