# AGENTS.md

Guidance for AI coding agents working on japyd.

## Project

japyd is a Python library to build JSON:API servers with Flask or FastAPI and Pydantic 2, with the JsonApiDotNetCore
filter syntax for query parameters. Published on PyPI as `japyd`, with the extras `japyd[flask]`, `japyd[fastapi]`
and `japyd[client]`; `japyd` alone is the framework independent core.

Core, depending only on Pydantic:

- `src/japyd/jsonapi.py`: JSON:API document models, flatten/extract helpers
- `src/japyd/models.py`: `JsonApiBaseModel`, conversion to resources, `resolve_attr` and `match` for filtering
- `src/japyd/dotnet.py`: `JsonApiQueryModel`, query parameter and filter parsing, pagination and responses
- `src/japyd/filter.py`: `Oper` enum and `FilterError`
- `src/japyd/errors.py`: `JsonApiError` and its subclasses (HTTP status, error document)
- `src/japyd/media_type.py`: JSON:API media type negotiation (415, 406, response content type)
- `src/japyd/context.py`: query parameters of the current request, set by the integrations

Integrations and tools:

- `src/japyd/flask.py`: Flask extension `JsonApiApp`
- `src/japyd/fastapi.py`: FastAPI extension `JsonApiApp`, `JsonApiQuery` dependency, `JsonApiRoute`, `JsonApiRouter`
- `src/japyd/client.py`: `JapydClient`, needs requests (`client` extra)
- `src/japyd/cli.py`: `japyd-skill` command installing the Agent Skill
- `src/japyd/skills/japyd/SKILL.md`: Agent Skill for japyd users, shipped in the wheel

Tests, one file per feature:

- `tests/`: core tests, run without any framework installed
- `tests/common/`: HTTP behavior tests, run on both the Flask and the FastAPI test applications (`flask_app.py`,
  `fastapi_app.py`, with the same routes)
- `tests/flask_only/`, `tests/fastapi_only/`: framework specific tests, skipped if the framework is not installed

## Commands

```bash
pdm install -G dev      # install with dev dependencies
pdm run tests           # ruff + mypy + pytest, as in CI
pdm run pytest          # tests only
```

## Conventions

- Python 3.11+, CI runs 3.11 to 3.14.
- `ruff check src` and `mypy src` must pass.
- Only `flask.py` and `fastapi.py` import a web framework (`client.py` imports requests); `__init__.py` imports them
  lazily. CI checks it by running the tests with each extra installed alone, with the latest and the minimum
  supported versions of Flask and FastAPI: update the `flask-min` and `fastapi-min` jobs of `tests.yml` with the
  minimum versions of `pyproject.toml`.
- Raise `JsonApiError` subclasses in the core, never framework exceptions; `models.py` raises `FilterError`,
  converted to `BadRequestError` (400) in `dotnet.py`. A `JsonApiError` is not a `ValueError`, so it goes through the
  pydantic validators.
- Filter syntax errors raise `UnprocessableEntityError` (422).
- Keep Flask and FastAPI behaviors identical (statuses, documents, content types): test an HTTP behavior in
  `tests/common/`, adding the route to both test applications.
- Follow JsonApiDotNetCore semantics for filters; document any japyd extension in the README.
- Add tests for every behavior change; update the README, `llms.txt` and the Agent Skill
  `src/japyd/skills/japyd/SKILL.md` when the public API changes.
- Before each commit, review the staged diff against `src/japyd/skills/japyd/SKILL.md` and update the skill in the
  same commit if a change affects how users write japyd code (API, defaults, status codes, query syntax, errors).
  Keep it short: rules and examples for users, not a changelog.
- The version is in `pyproject.toml`; a push on `main` with a new version publishes to PyPI.
