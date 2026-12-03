# M2 Profile, Session and Cache. Build from the repository root:
#   docker build -f services/profiles/Dockerfile -t profiles:<sha> .
# Migrations: run `alembic upgrade head` before the app (init container on Kubernetes).

FROM python:3.12.16-slim-trixie AS build
WORKDIR /app
# Exact versions with sha256 hashes (scripts/lock_requirements.sh). Wheels only:
# no package's setup script runs, and a tampered or unexpected package fails the build.
COPY services/profiles/requirements.lock .
RUN pip install --no-cache-dir --prefix=/install --only-binary :all: --require-hashes \
    -r requirements.lock

FROM python:3.12.16-slim-trixie
RUN useradd --create-home --uid 10001 app
WORKDIR /app
COPY --from=build /install /usr/local
COPY libs/common/ideagate_common ./ideagate_common
COPY services/profiles/profile_service ./profile_service
COPY services/profiles/alembic.ini ./alembic.ini
COPY services/profiles/migrations ./migrations
ENV PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app
USER 10001
EXPOSE 8000
CMD ["uvicorn", "profile_service.main:app", "--host", "0.0.0.0", "--port", "8000"]
