# Contributing to OpenGEO

Thank you for helping improve OpenGEO.

## Development setup

1. Copy `.env.example` to `.env` and set local secrets.
2. Start Postgres and the API with Docker Compose, or run unit tests against SQLite.
3. Backend: `cd app && uv sync --all-extras && uv run pytest tests/ -q`
4. Frontend: `cd web && npm ci && npm run typecheck && npm test`

Use demo mode for UI work that should not call paid APIs:

```bash
AEO_DEMO_MODE=true
```

## Pull requests

- Keep changes focused.
- Add or update tests for behavior changes.
- Do not commit secrets, real customer data, or paid-query dumps.
- Document metric or API changes.
- Use conventional commit prefixes: `feat`, `fix`, `docs`, `test`, `chore`, `refactor`.

## Code of conduct

Participation is governed by [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md).

## Security

Report vulnerabilities as described in [SECURITY.md](SECURITY.md).
