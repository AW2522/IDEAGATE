# M4 Scouts: one image for both the API (default command) and the scheduled runs
# (Kubernetes CronJobs run `python -m scout_service.job <source>`). Build from the
# repository root:
#   docker build -f services/scouts/Dockerfile -t scouts:<sha> .

FROM python:3.12.16-slim-trixie AS build
WORKDIR /app
# Exact versions with sha256 hashes (scripts/lock_requirements.sh). Wheels only:
# no package's setup script runs, and a tampered or unexpected package fails the build.
COPY services/scouts/requirements.lock .
RUN pip install --no-cache-dir --prefix=/install --only-binary :all: --require-hashes \
    -r requirements.lock

FROM python:3.12.16-slim-trixie
RUN useradd --create-home --uid 10001 app \
 && mkdir -p /data/snapshots && chown 10001 /data/snapshots
WORKDIR /app
COPY --from=build /install /usr/local
COPY libs/common/ideagate_common ./ideagate_common
COPY services/scouts/scout_service ./scout_service
# Scout plans; on Kubernetes the `scouts-config` ConfigMap is mounted over /config.
COPY config/scouts.yaml /config/scouts.yaml
ENV PYTHONPATH=/app \
    SCOUTS_CONFIG=/config/scouts.yaml \
    SNAPSHOT_DIR=/data/snapshots \
    PYTHONUNBUFFERED=1
USER 10001
VOLUME /data/snapshots
EXPOSE 8000
CMD ["uvicorn", "scout_service.main:app", "--host", "0.0.0.0", "--port", "8000"]
