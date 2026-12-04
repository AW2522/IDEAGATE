# M8 Idea Generator (Gap Analyst, Ideator, Skeptic debate). Build from the repository root:
#   docker build -f services/generator/Dockerfile -t generator:<sha> .

FROM python:3.12.16-slim-trixie AS build
WORKDIR /app
# Exact versions with sha256 hashes (scripts/lock_requirements.sh), wheels only.
COPY services/generator/requirements.lock .
RUN pip install --no-cache-dir --prefix=/install --only-binary :all: --require-hashes \
    -r requirements.lock

FROM python:3.12.16-slim-trixie
RUN useradd --create-home --uid 10001 app
WORKDIR /app
COPY --from=build /install /usr/local
COPY libs/common/ideagate_common ./ideagate_common
COPY services/generator/generator_service ./generator_service
ENV PYTHONPATH=/app \
    PYTHONUNBUFFERED=1
USER 10001
EXPOSE 8000
CMD ["uvicorn", "generator_service.main:app", "--host", "0.0.0.0", "--port", "8000"]
