# M11 Verdict Engine. Build from the repository root:
#   docker build -f services/verdict/Dockerfile -t verdict:<sha> .

FROM python:3.12.16-slim-trixie AS build
WORKDIR /app
# Exact versions with sha256 hashes (scripts/lock_requirements.sh). Wheels only:
# no package's setup script runs, and a tampered or unexpected package fails the build.
COPY services/verdict/requirements.lock .
RUN pip install --no-cache-dir --prefix=/install --only-binary :all: --require-hashes \
    -r requirements.lock

FROM python:3.12.16-slim-trixie
RUN useradd --create-home --uid 10001 app
WORKDIR /app
COPY --from=build /install /usr/local
COPY libs/common/ideagate_common ./ideagate_common
COPY services/verdict/verdict_engine ./verdict_engine
COPY config/verdict.yaml /config/verdict.yaml
ENV PYTHONPATH=/app \
    VERDICT_CONFIG=/config/verdict.yaml \
    PYTHONUNBUFFERED=1
USER 10001
EXPOSE 8000
CMD ["uvicorn", "verdict_engine.main:app", "--host", "0.0.0.0", "--port", "8000"]
