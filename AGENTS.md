# Repository Guidelines

## Project Structure & Module Organization

This is a Python 3.11 FastAPI project for medical agent workflows.

- `src/main.py` creates the FastAPI app and registers routers.
- `src/api/routers/` contains HTTP endpoints, currently including chat routes.
- `src/agents/` contains agent logic: `inquiry/` for the smart consultation flow, `knowledge/` for multi-channel RAG, `workers/` for specialist agents, and `tools/` for LangChain tools.
- `src/core/` holds settings, exceptions, logging, schemas, and repository helpers.
- `src/infra/` contains PostgreSQL, Redis, Chroma, MinIO, and Neo4j clients.
- `src/modules/medical/` defines SQLAlchemy medical data models.
- `scripts/` contains data initialization jobs.
- `alembic/` contains database migrations.
- `test/` contains pytest tests.
- `data/raw/` stores local source datasets such as `medical.json`; do not commit private or licensed data unless approved.

## Build, Test, and Development Commands

Create and activate the environment:

```sh
conda create -n tiangong python=3.11
conda activate tiangong
pip install -r requirements.txt
```

Run local services:

```sh
docker compose up -d
```

Run migrations and data setup:

```sh
alembic upgrade head
python scripts/init_postgres.py
python scripts/init_neo4j.py
python scripts/init_symptom_index.py
```

Start the API:

```sh
uvicorn src.main:app --port 8080 --reload
```

Run tests:

```sh
pytest
```

## Coding Style & Naming Conventions

Use 4-space indentation, type hints for public functions, and `snake_case` for modules, functions, and variables. Use `PascalCase` for Pydantic and SQLAlchemy models. Keep imports rooted at `src.*` rather than bare package paths. No formatter or linter is currently configured; keep changes consistent with nearby code and avoid broad style-only rewrites.

## Testing Guidelines

Tests use `pytest` and `pytest-asyncio`; async tests are auto-detected via `pytest.ini`. Place tests in `test/` and name files `test_*.py`. Prefer focused tests for agent routing, RAG tools, database queries, and API responses. Mark or isolate tests that require external services or model API keys.

## Commit & Pull Request Guidelines

Recent commits do not show a strict convention, so use clear imperative messages such as `Add knowledge RAG fusion test` or `Fix NL2SQL validation scope`. Pull requests should include a short summary, test results, required environment variables, migration notes, and any data-service prerequisites. Link issues when available and include API examples for endpoint changes.

## Security & Configuration Tips

Copy `.env.example` to `.env` locally and never commit real secrets. Keep API keys, database passwords, and patient data out of logs and fixtures. Treat medical outputs as decision support only; preserve safety disclaimers and emergency escalation behavior.
