# M7 Niche and Trend Analyst: one image for the API (default command) and the analysis
# run (the Kubernetes CronJob runs `python -m analyst_service.analyze`). Build from the
# repository root:
#   docker build -f services/analyst/Dockerfile -t analyst:<sha> .
# No model inside: clustering reads the card embeddings M6 already stored.

FROM python:3.12.16-slim-trixie AS build
WORKDIR /app
# Exact versions with sha256 hashes (scripts/lock_requirements.sh), wheels only.
COPY services/analyst/requirements.lock .
RUN pip install --no-cache-dir --prefix=/install --only-binary :all: --require-hashes \
    -r requirements.lock

FROM python:3.12.16-slim-trixie
RUN useradd --create-home --uid 10001 app
WORKDIR /app
COPY --from=build /install /usr/local
COPY libs/common/ideagate_common ./ideagate_common
COPY services/analyst/analyst_service ./analyst_service
# Analysis settings; on Kubernetes the `analyst-config` ConfigMap is mounted over /config.
COPY config/analyst.yaml /config/analyst.yaml
ENV PYTHONPATH=/app \
    ANALYST_CONFIG=/config/analyst.yaml \
    PYTHONUNBUFFERED=1
USER 10001
EXPOSE 8000
CMD ["uvicorn", "analyst_service.main:app", "--host", "0.0.0.0", "--port", "8000"]
