# OpenGEO

Open source monitor for **Generative Engine Optimization (GEO)** and **Answer Engine Optimization (AEO)**.

OpenGEO measures how a brand appears in Google AI Overviews, LLM answers (ChatGPT, Gemini, Perplexity via authorized APIs), and classic organic SERP. One deployment tracks one brand and one or more country/language markets. The product is independent of any customer organization.

This repository is a self-hosted product. It is not a hosted SaaS.

## Screenshots

Captured from a clean demo install. Empty KPI states appear until the first run; the demo pipeline then fills the dashboards with synthetic measurements.

![Login screen after first-admin setup](docs/screenshots/login.png)

![Today dashboard after a demo run](docs/screenshots/today-with-demo.png)

![Visibility dashboard after a demo run](docs/screenshots/visibility-with-demo.png)

## What it measures

Observed metrics come from stored runs:

- Brand mentions and citations
- AI Overview presence vs brand presence inside the overview
- Citation sources and domains
- Share of voice against tracked competitors
- Sentiment labels on stored answers
- Historical series by market
- Query cost and budget gates

Forecasts and opportunity scores are **estimates**. Definitions: `GET /api/metrics/definitions` and [`docs/METRICS.md`](docs/METRICS.md).

Demo mode (`AEO_DEMO_MODE=true`) uses a mock provider and synthetic prompts. Those rows are labeled as demonstration data and are not live measurements.

## Quick start

Requirements: Docker Compose, Python 3.12, Node 22.

```bash
cp .env.example .env
# Set POSTGRES_PASSWORD, AEO_API_KEY, and AEO_SECRETS_KEY
docker compose --profile ui up -d --build
```

Open http://127.0.0.1:8180 and create the first administrator. There is no default password.

| Surface | URL |
|---|---|
| Dashboard | http://127.0.0.1:8180 |
| API health | http://127.0.0.1:8100/health |
| Vite dev | http://localhost:5180 |

Production overlay:

```bash
docker compose -f docker-compose.yml -f docker-compose.prod.yml --profile ui up -d --build
```

## First-run setup

1. Create the first admin (or set `AEO_BOOTSTRAP_ADMIN_*` and change those credentials).
2. Save the one-time recovery code.
3. Confirm brand and domain.
4. Confirm the base market.
5. Add at least one competitor.
6. Connect DataForSEO, or enable demo mode.

Budgets, extra users, alerts, and additional markets stay in **Sistema**.

## Providers

Each installation uses its own API keys. OpenGEO does not ship shared credentials.

| Provider | Role |
|---|---|
| DataForSEO | Authorized SERP, AI Overview, and LLM response APIs |
| Mock | Deterministic synthetic observations for demo and tests |
| OpenRouter | Optional research LLM (prompt reformulation), not run ingestion |

Respect each provider's terms of use. Do not run paid queries without authorization.

## Documentation

| Doc | Contents |
|---|---|
| [docs/INSTALL.md](docs/INSTALL.md) | Install, upgrade, backup, restore |
| [docs/PUBLICATION.md](docs/PUBLICATION.md) | Demo isolation, DNS pin, history audit |
| [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) | Stack and pipeline |
| [docs/METRICS.md](docs/METRICS.md) | Observed vs estimated indicators |
| [docs/PROVIDERS.md](docs/PROVIDERS.md) | Adding a provider |
| [docs/API.md](docs/API.md) | REST API |
| [docs/MCP.md](docs/MCP.md) | MCP tools |
| [docs/OPERATIONS.md](docs/OPERATIONS.md) | Runs, cron, troubleshooting |
| [SECURITY.md](SECURITY.md) | Vulnerability reporting |
| [CONTRIBUTING.md](CONTRIBUTING.md) | How to contribute |

## Tests

```bash
cd app && uv sync --all-extras && uv run pytest tests/ -q
cd web && npm ci && npm run typecheck && npm test && npm run build
```

## Stack

- FastAPI, Python 3.12
- React 18, TypeScript, Vite
- PostgreSQL 16
- Docker Compose

## License

MIT. See [LICENSE](LICENSE).
