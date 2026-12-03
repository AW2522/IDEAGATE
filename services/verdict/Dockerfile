# M11 Verdict Engine. Build from the repository root:
#   docker build -f services/verdict/Dockerfile -t verdict:<sha> .

FROM python:3.12.16-slim-trixie AS build
WORKDIR /app
COPY services/verdict/requirements.txt .
COPY libs/common /libs/common
RUN pip install --no-cache-dir --prefix=/install -r requirements.txt /libs/common

FROM python:3.12.16-slim-trixie
RUN useradd --create-home --uid 10001 app
WORKDIR /app
COPY --from=build /install /usr/local
COPY services/verdict/verdict_engine ./verdict_engine
COPY config/verdict.yaml /config/verdict.yaml
ENV VERDICT_CONFIG=/config/verdict.yaml \
    PYTHONUNBUFFERED=1
USER 10001
EXPOSE 8000
CMD ["uvicorn", "verdict_engine.main:app", "--host", "0.0.0.0", "--port", "8000"]
