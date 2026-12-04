# Evaluation image: the retrieval quality gate (scripts/eval_retrieval.py) as a Kubernetes
# Job, run nightly by Jenkins against the cluster's Postgres (Project Guide 7 and 8.2).
# It needs the kb code and models (search) plus Alembic and the M2 migrations (a throwaway
# database is created, migrated, filled with the frozen sample and dropped afterwards).
# Build from the repo root:  docker build -f eval/Dockerfile -t ideagate-eval:<sha> .

FROM python:3.12.16-slim-trixie AS models
COPY scripts/fetch_models.py /src/fetch_models.py
WORKDIR /
RUN python /src/fetch_models.py models

FROM python:3.12.16-slim-trixie AS build
WORKDIR /app
# The two services pin the same versions of their shared libraries, so both hash-locked
# files install together (kb: search and models; profiles: Alembic and the migrations).
COPY services/kb/requirements.lock kb.lock
COPY services/profiles/requirements.lock profiles.lock
RUN pip install --no-cache-dir --prefix=/install --only-binary :all: --require-hashes \
    -r kb.lock -r profiles.lock

FROM python:3.12.16-slim-trixie
RUN useradd --create-home --uid 10001 app
WORKDIR /app
COPY --from=build /install /usr/local
COPY --from=models /models /models
# The script finds its imports from the repository layout, so the image keeps it.
COPY libs/common/ideagate_common libs/common/ideagate_common
COPY services/kb/kb_service services/kb/kb_service
COPY services/profiles/profile_service services/profiles/profile_service
COPY services/profiles/migrations services/profiles/migrations
COPY services/profiles/alembic.ini services/profiles/alembic.ini
COPY scripts/eval_retrieval.py scripts/eval_retrieval.py
COPY eval/retrieval eval/retrieval
ENV MODELS_DIR=/models \
    PYTHONUNBUFFERED=1
USER 10001
CMD ["python", "scripts/eval_retrieval.py", "--check"]
