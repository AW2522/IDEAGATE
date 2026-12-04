#!/usr/bin/env bash
# Regenerate services/*/requirements.lock from services/*/requirements.txt.
# Each lock pins every package (transitive ones included) with sha256 hashes; the
# Dockerfiles install with --require-hashes --only-binary :all:, so a changed or
# unexpected package fails the build and no setup script ever runs.
# Resolution runs in the same Linux Python image the services use, so the locks
# match the containers, not the developer's laptop.
#   Usage: bash scripts/lock_requirements.sh      (after editing a requirements.txt)
set -euo pipefail

IMAGE=python:3.12.16-slim-trixie
PIP_TOOLS=pip-tools==7.5.0
SERVICES=(verdict profiles traces orchestrator gateway tools scouts kb analyst scorers critic generator)

# MSYS_NO_PATHCONV keeps Git Bash on Windows from rewriting the container paths.
MSYS_NO_PATHCONV=1 docker run --rm -v "$(pwd -W 2>/dev/null || pwd):/src" -w /src "$IMAGE" sh -ec "
  pip install --quiet --root-user-action=ignore $PIP_TOOLS &&
  for s in ${SERVICES[*]}; do
    echo \"== \$s\"
    pip-compile --quiet --generate-hashes --allow-unsafe --strip-extras --no-emit-index-url \
      --output-file services/\$s/requirements.lock services/\$s/requirements.txt
  done
"
