# M1 API Gateway. Build from the repository root:
#   docker build -f services/gateway/Dockerfile -t gateway:<sha> .

FROM python:3.12.16-slim-trixie AS build
WORKDIR /app
COPY services/gateway/requirements.txt .
COPY libs/common /libs/common
RUN pip install --no-cache-dir --prefix=/install -r requirements.txt /libs/common

FROM python:3.12.16-slim-trixie
RUN useradd --create-home --uid 10001 app
WORKDIR /app
COPY --from=build /install /usr/local
COPY services/gateway/gateway_api ./gateway_api
ENV PYTHONUNBUFFERED=1
USER 10001
EXPOSE 8000
CMD ["uvicorn", "gateway_api.main:app", "--host", "0.0.0.0", "--port", "8000"]
