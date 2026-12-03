# M13 Traces. Build from the repository root:
#   docker build -f services/traces/Dockerfile -t traces:<sha> .

FROM python:3.12.16-slim-trixie AS build
WORKDIR /app
COPY services/traces/requirements.txt .
COPY libs/common /libs/common
RUN pip install --no-cache-dir --prefix=/install -r requirements.txt /libs/common

FROM python:3.12.16-slim-trixie
RUN useradd --create-home --uid 10001 app \
 && mkdir -p /data/traces && chown 10001 /data/traces
WORKDIR /app
COPY --from=build /install /usr/local
COPY services/traces/trace_service ./trace_service
ENV TRACE_DIR=/data/traces \
    PYTHONUNBUFFERED=1
USER 10001
VOLUME /data/traces
EXPOSE 8000
CMD ["uvicorn", "trace_service.main:app", "--host", "0.0.0.0", "--port", "8000"]
