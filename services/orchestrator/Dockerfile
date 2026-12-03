# M3 Orchestrator. Build from the repository root:
#   docker build -f services/orchestrator/Dockerfile -t orchestrator:<sha> .

FROM python:3.12.16-slim-trixie AS build
WORKDIR /app
COPY services/orchestrator/requirements.txt .
COPY libs/common /libs/common
RUN pip install --no-cache-dir --prefix=/install -r requirements.txt /libs/common

FROM python:3.12.16-slim-trixie
RUN useradd --create-home --uid 10001 app
WORKDIR /app
COPY --from=build /install /usr/local
COPY services/orchestrator/orchestrator_service ./orchestrator_service
ENV PYTHONUNBUFFERED=1
USER 10001
EXPOSE 8000
CMD ["uvicorn", "orchestrator_service.main:app", "--host", "0.0.0.0", "--port", "8000"]
