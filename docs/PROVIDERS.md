# Providers

OpenGEO talks to measurement sources through a small registry in `app/aeo/providers/`.

## Contract

A provider exposes:

- `info` — id, name, kind, paid/demo flags, notes
- `configured()` — whether this installation has the required credentials
- `estimate_cost_usd()` — cost preview before a paid run
- `fetch_observation()` — one normalized observation

Normalized observations include `observed` and `demo` flags. Mock data must set `observed=False` and `demo=True`.

## Built-in providers

| ID | Paid | Notes |
|---|---|---|
| `dataforseo` | yes | Live ingestion still goes through the existing run pipeline and `dfs_client` |
| `mock` | no | Deterministic synthetic answers for demo and tests |

`GET /api/providers` lists the catalog.

## Adding a provider

1. Create `app/aeo/providers/<name>.py` implementing the contract.
2. Register it in `app/aeo/providers/registry.py`.
3. Store credentials with the installation's own keys. Encrypt secrets with `AEO_SECRETS_KEY`.
4. Add retries, rate limits, and budget checks before any paid call.
5. Add unit tests with recorded or synthetic fixtures. Do not call paid APIs in CI.
6. Document terms-of-use constraints in this file.

## Credentials

Each installation supplies its own API keys. OpenGEO does not redistribute provider responses beyond what the operator stores in their own database.

Respect DataForSEO, OpenRouter, and any future provider terms, including restrictions on caching and republication.
