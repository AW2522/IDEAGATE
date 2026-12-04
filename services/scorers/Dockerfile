# M9 Validation agents (rubric scorers). Build from the repository root:
#   docker build -f services/scorers/Dockerfile -t scorers:<sha> .
# No model inside: scores come from the hosted model at LLM_BASE_URL (later the fine-tuned
# M10 container, same API). Rubrics are baked in; on Kubernetes the `rubrics` ConfigMap
# is mounted over /rubrics.

FROM python:3.12.16-slim-trixie AS build
WORKDIR /app
# Exact versions with sha256 hashes (scripts/lock_requirements.sh), wheels only.
COPY services/scorers/requirements.lock .
RUN pip install --no-cache-dir --prefix=/install --only-binary :all: --require-hashes \
    -r requirements.lock

FROM python:3.12.16-slim-trixie
RUN useradd --create-home --uid 10001 app
WORKDIR /app
COPY --from=build /install /usr/local
COPY libs/common/ideagate_common ./ideagate_common
COPY services/scorers/scorer_service ./scorer_service
COPY rubrics /rubrics
ENV PYTHONPATH=/app \
    RUBRICS_DIR=/rubrics \
    PYTHONUNBUFFERED=1
USER 10001
EXPOSE 8000
CMD ["uvicorn", "scorer_service.main:app", "--host", "0.0.0.0", "--port", "8000"]
