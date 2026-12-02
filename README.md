# IdeaGate: Idea Generator with Go / No-Go

A multi-agent system that helps students choose a project. It collects ideas and products
from public sources into a knowledge base. It then **discovers** ideas that fit a student's profile
and **validates** ideas with a GO / PIVOT / NO-GO / INSUFFICIENT EVIDENCE verdict backed by
cited evidence.

CS4032 Software Construction and Development, semester project.

## Key design rule

Language models only produce **evidence-backed scores**. The verdict is always decided by the
**Verdict Engine (M11)**, which is plain, deterministic, unit-tested code configured by
[`config/verdict.yaml`](config/verdict.yaml).

## Repository layout

| Path | Contents |
|---|---|
| `libs/common/` | Shared data schemas (Pydantic), used by every service |
| `schemas/` | Generated JSON Schema files for every data contract |
| `services/` | One folder and one Docker image per module (M1 to M13) |
| `jobs/` | Ingestion, fine-tuning and evaluation jobs |
| `config/`, `rubrics/`, `eval/` | Verdict rules, versioned rubrics, labelled evaluation sets |
| `k8s/` | Kubernetes manifests |
| `docs/` | Report, design decision records, AI-usage log |

## Local development

Requirements: Python 3.12, Docker, Node 20+, minikube.

```bash
cp .env.example .env               # then fill in the values
py -3.12 -m venv .venv
.venv\Scripts\activate             # Windows (source .venv/bin/activate on Linux/macOS)
pip install -r requirements-dev.txt
pytest libs services               # run all unit tests (no servers needed)
docker compose up -d --build       # Postgres (pgvector), Redis and the services
```

Then open **http://localhost:8080**, sign up and save a profile.

Running services (local ports):

| Module | URL | API docs |
|---|---|---|
| M1 Web UI | http://localhost:8080 | |
| M1 API Gateway (the only public API) | http://localhost:8000 | http://localhost:8000/docs |
| M2 Profile, Session and Cache (internal) | http://localhost:8002 | http://localhost:8002/docs |
| M11 Verdict Engine (internal) | http://localhost:8011 | http://localhost:8011/docs |

Smoke tests against running services:

```bash
python scripts/smoke_stack.py http://localhost:8080      # whole path, as a browser uses it
python scripts/smoke_verdict.py http://localhost:8011
python scripts/smoke_profiles.py http://localhost:8002
```

UI development with hot reload (gateway from compose on port 8000):

```bash
cd services/ui && npm ci && npm run dev    # http://localhost:5173
```

Full start-up instructions for the whole system are added as the modules are built.

## Team

| Member | GitHub |
|---|---|
| Muhammad Abdul Wadood | @AW2522 |
| Jehangir Ahmed | @jehangirahmed871-create |

Progress against every requirement: [docs/CHECKLIST.md](docs/CHECKLIST.md).
