# M1 Web UI. Build from the repository root:
#   docker build -f services/ui/Dockerfile -t ui:<sha> .
# The gateway address is NOT baked in: set GATEWAY_URL when the container starts.

FROM node:24.23.0-alpine3.24 AS build
WORKDIR /app
COPY services/ui/package.json services/ui/package-lock.json ./
RUN npm ci --no-audit --no-fund --ignore-scripts
COPY services/ui/ ./
RUN npm run build

# nginx-unprivileged runs as a non-root user and listens on 8080.
FROM nginxinc/nginx-unprivileged:1.31.7-alpine3.24
# Pull in Alpine security fixes released after the base image was built
# (e.g. brotli-libs CVE-2026-111497). The base image switches to the nginx user,
# so become root for the upgrade and switch back afterwards.
USER root
RUN apk upgrade --no-cache
USER 101
COPY --from=build /app/dist /usr/share/nginx/html
# Files in /etc/nginx/templates are filled from environment variables at start-up.
COPY services/ui/nginx.conf.template /etc/nginx/templates/default.conf.template
ENV GATEWAY_URL=http://gateway:8000
EXPOSE 8080
