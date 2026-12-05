# NEXUS Backend Architecture

## 1. Overview

The NEXUS backend is a Python 3.13 **FastAPI** modular monolith rooted at `services/api/`. It serves as the control-plane API and module orchestration layer, keeping domain logic cleanly separated from HTTP transport and persistence details.

## 2. Service Layout (`services/api/`)

```text
services/api/
├── app/
│   ├── main.py                 # App factory (create_app) & lifespan management
│   ├── core/
│   │   ├── config.py           # Typed pydantic-settings environment configuration
│   │   ├── logging.py          # Structured stdout logging setup
│   │   └── exceptions.py       # Domain exceptions & uniform JSON error handlers
│   ├── api/
│   │   └── routes/
│   │       ├── health.py       # /health, /ready, /api/v1
│   │       └── projects.py     # /api/v1/projects CRUD foundation
│   ├── database/
│   │   ├── base.py             # SQLAlchemy DeclarativeBase + constraint naming
│   │   ├── session.py          # DatabaseManager & FastAPI get_db dependency
│   │   └── models/
│   │       └── project.py      # Initial Project ORM model
│   └── schemas/
│       ├── common.py           # Health, readiness, API info schemas
│       └── project.py          # ProjectCreate, ProjectRead, ProjectListResponse
├── alembic/                    # Database migrations (Alembic)
├── tests/                      # Isolated pytest suite (SQLite-backed)
├── alembic.ini
├── pyproject.toml
└── requirements.txt
```

## 3. Lifecycle & State Management

- **No global mutable DB state**: `create_app()` initializes `DatabaseManager` inside the FastAPI `lifespan` context manager and attaches it to `app.state.db`, disposing the connection pool cleanly on shutdown.
- **Session lifecycle**: `get_db()` yields a scoped SQLAlchemy `Session` per request, rolls back on unhandled exceptions, and always closes the session in `finally`.
- **Uniform error envelope**: All `NexusError` subclasses and FastAPI `RequestValidationError` responses return:
  ```json
  {
    "error": {
      "code": "not_found",
      "message": "Project '...' was not found."
    }
  }
  ```

## 4. Endpoints (Stage 2)

| Method | Path | Purpose | Status Codes |
| :--- | :--- | :--- | :--- |
| `GET` | `/health` | Process liveness (no external dependencies) | `200` |
| `GET` | `/ready` | Dependency readiness (`SELECT 1` DB probe, no credential leaks) | `200`, `503` |
| `GET` | `/api/v1` | API version and environment metadata | `200` |
| `GET` | `/docs` | Interactive OpenAPI (Swagger) documentation | `200` |
| `POST` | `/api/v1/projects` | Register a new project (UUID primary key) | `201`, `422`, `503` |
| `GET` | `/api/v1/projects` | List projects with `limit`/`offset` pagination | `200`, `503` |
| `GET` | `/api/v1/projects/{project_id}` | Fetch a single project by UUID | `200`, `404`, `422`, `503` |

