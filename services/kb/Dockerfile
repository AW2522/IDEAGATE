# M6 knowledge base: one image for the search API (default command) and ingestion
# (the Kubernetes CronJob runs `python -m kb_service.ingest`). Build from the repo root:
#   docker build -f services/kb/Dockerfile -t kb:<sha> .
# The two ONNX models (~225 MB) are downloaded at build time, pinned to a commit and
# checked against sha256 hashes (scripts/fetch_models.py), so a pod never downloads
# anything and works behind the NetworkPolicy.

FROM python:3.12.16-slim-trixie AS models
COPY scripts/fetch_models.py /src/fetch_models.py
# The script writes only into a folder of the current directory: /models here.
WORKDIR /
RUN python /src/fetch_models.py models

FROM python:3.12.16-slim-trixie AS build
WORKDIR /app
# Exact versions with sha256 hashes (scripts/lock_requirements.sh), wheels only.
COPY services/kb/requirements.lock .
RUN pip install --no-cache-dir --prefix=/install --only-binary :all: --require-hashes \
    -r requirements.lock

FROM python:3.12.16-slim-trixie
RUN useradd --create-home --uid 10001 app
WORKDIR /app
COPY --from=build /install /usr/local
COPY --from=models /models /models
COPY libs/common/ideagate_common ./ideagate_common
COPY services/kb/kb_service ./kb_service
ENV PYTHONPATH=/app \
    MODELS_DIR=/models \
    PYTHONUNBUFFERED=1
USER 10001
EXPOSE 8000
CMD ["uvicorn", "kb_service.main:app", "--host", "0.0.0.0", "--port", "8000"]
