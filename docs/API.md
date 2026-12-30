# API REST v1.0.0

Base URL: `http://127.0.0.1:{AEO_API_PORT}` (default **8100**) — en producción acceder vía nginx `/api/` en el puerto web (tu dominio de despliegue).

Catálogo machine-readable: `GET /api/meta/integration`. Guía MCP: [`docs/MCP.md`](MCP.md). Panel: **Sistema → API y MCP**.

## Auth

Cuando `AEO_API_KEY` está definida, todas las rutas excepto `/health` requieren:

- `X-API-Key: <AEO_API_KEY>` (inyectada por nginx en el dashboard `/api/`), o
- `Authorization: Bearer <AEO_API_KEY>` (scripts, MCP)

`/mcp` **no** recibe key inyectada; el cliente externo debe autenticarse.

### Login de usuarios (cookie `aeo_session`)

| Método | Ruta | Descripción |
|---|---|---|
| POST | `/api/auth/login` | `{ email, password }` → Set-Cookie + user |
| POST | `/api/auth/setup` | Público solo si no hay usuarios: exige `install_token`, crea el primer admin y devuelve el recovery code una vez |
| GET | `/api/auth/login-hints` | Público: `needs_setup`, `recovery_available`. Nunca devuelve password ni recovery code |
| POST | `/api/auth/change-credentials` | Sesión: guarda email/password en BBDD, rota recovery code, renueva cookie |
| POST | `/api/auth/ack-recovery-code` | Sesión: confirma que el operador guardó el código |
| POST | `/api/auth/recovery` | Público con rate limit: `{ recovery_code, email, password }` restablece el admin |
| GET | `/api/providers` | Catálogo de proveedores |
| GET | `/api/metrics/definitions` | Definiciones de métricas observadas y estimadas |
| POST | `/api/auth/logout` | Invalida sesión |
| GET | `/api/auth/me` | Usuario de sesión (no service) |
| GET | `/api/admin/setup-status` | Progreso del onboarding faseado |
| PATCH | `/api/admin/brand` | Confirmar marca/dominio (**admin**) |
| PATCH | `/api/admin/markets/base` | Confirmar mercado base (**admin**) |
| GET | `/api/admin/users` | Listar usuarios (**admin**) |
| POST | `/api/admin/users` | Crear usuario (**admin**) |
| PATCH | `/api/admin/users/{id}` | Editar email/rol/activo/password (**admin**) |
| DELETE | `/api/admin/users/{id}` | Eliminar usuario (**admin**) |

Roles híbridos:

- **admin** — todas las mutaciones
- **viewer** — solo lectura + `POST/PATCH /api/opportunities` y `POST /api/opportunities/bulk-status`

Sin cookie de sesión, la API key actúa como cliente máquina (**admin**). Con
`AEO_REQUIRE_USER_SESSION=true`, los scripts deben enviar `X-AEO-Service: 1`.
Legacy: `X-AEO-Role: viewer` aplica el mismo allowlist híbrido en llamadas sin sesión.

## Health

```
GET /health
```

```json
{
  "status": "ok",
  "api_version": "0.7.0",
  "db_backend": "postgresql",
  "features": [
    "kpis", "visibility", "prompt_detail", "classic_sov", "aio_overlap",
    "cluster_crud", "research_discover", "research_generate",
    "runs_estimate", "runs_start", "live_test", "auth_users"
  ],
  "active_prompts": 143,
  "last_run": { "run_id": "...", "status": "ok", "mode": "serp" }
}
```

## Visibilidad y KPIs

| Método | Ruta | Descripción |
|---|---|---|
| GET | `/api/kpis?week=` | KPIs globales por semana ISO (default: última semana en vistas). Convención A: la etiqueta coincide con el `run_id` semanal `YYYY-Www`. No combinar con `latest_run=true` (ese flag gana y ignora `week`). |
| GET | `/api/kpis?latest_run=true` | KPIs de la última ejecución `ok` (híbrido SERP+LLM); incluye `data_health` |
| GET | `/api/kpis?latest_run=true&allow_partial=true` | Igual pero permite `partial` (`data_health.using_partial`) |
| GET | `/api/kpis?run_id=` | KPIs de una ejecución concreta |
| GET | `/api/kpis/compare?run_a=&run_b=` | Comparación: `a`/`b`; `deltas` LFL; `compatible`/`confidence`; `like_for_like` |
| GET | `/api/kpis/what-changed` | Última vs anterior ok SERP (deltas KPI) |
| GET | `/api/kpis/prompt-movers?limit=&allow_partial=` | Top prompts por Δ presencia (gains/drops) |
| GET | `/api/visibility?cluster=&engine=&week=&run_id=&latest_run=&allow_partial=` | Matriz por prompt |
| GET | `/api/clusters` | Resumen por cluster + `classic_sov` |
| GET | `/api/sov?cluster=&engine=&weeks=` | Serie AEO presence/citation (semanal) |
| GET | `/api/serp-sov?cluster=&weeks=` | Classic SERP SoV por dominio |
| GET | `/api/serp-sov/overlap?cluster=&week=` | AIO citations vs rank orgánico |
| GET | `/api/gaps?threshold=&week=&run_id=&latest_run=&allow_partial=` | Gaps; `latest_run` usa mismo par SERP+LLM que KPIs |
| GET | `/api/gaps/prompts?cluster=&engine=&run_id=&week=&latest_run=&allow_partial=` | Drilldown: prompts sin señal |

## Oportunidades

Cadencia: se regeneran tras cada run `ok`/`partial` (`opp_llm_enrich` + `OPENROUTER_MODEL_OPP`, fallback DFS Gemini).

| Método | Ruta | Descripción |
|---|---|---|
| GET | `/api/opportunities?status=&type=&limit=&offset=&latest_run=&source_run_id=` | Cola priorizada. `latest_run=true` filtra al último run. Tipos: `mejorar_contenido`, `pr_lb_medios`, `replicar_estrategia`, `recuperar_caida`, `gap_visibilidad`, `format_signal`, `cubrir_gap_rival`. |
| GET | `/api/opportunities/summary?latest_run=&source_run_id=` | Conteos + frescura: `last_source_run_id`, `last_generated_at`, `open_latest_run`, `open_older`, `cadence`, `by_type` |
| GET | `/api/opportunities/quick-wins?week=&limit=` | Top quick wins del último run (effort-aware) |
| POST | `/api/opportunities` | Crear manual |
| POST | `/api/opportunities/generate` | `{ run_id?, limit?, enrich? }` → incluye `llm_enrich: { status, provider, attempts }` |
| POST | `/api/opportunities/bulk-status` | `{ opportunity_ids, status }` |
| PATCH | `/api/opportunities/{id}` | Actualizar campos / estado |

## Runs (ingesta bajo demanda)

| Método | Ruta | Descripción |
|---|---|---|
| POST | `/api/runs/estimate` | Coste estimado sin ejecutar |
| POST | `/api/runs/start` | Lanzar corrida en background |
| GET | `/api/runs/active` | Corrida en curso + progreso (libera stales) |
| GET | `/api/runs/{run_id}` | Estado de una corrida (`coverage_rate`, `is_partial`, `error_summary`, `errors[]`, `source_run_id`) |
| GET | `/api/runs/{run_id}/coverage` | Planned vs ingested (snapshot `planned_prompt_ids`); missing por SERP / LLM engine; errores |
| POST | `/api/runs/{run_id}/retry-missing` | Continuar: nueva corrida solo con prompts faltantes (`source_run_id`) |
| POST | `/api/runs/{run_id}/abort` | Abortar en curso o liberar huérfano → status `aborted` |
| POST | `/api/runs/{run_id}/restart` | Reiniciar de 0: aborta si running + nuevo run completo del mismo alcance |
| GET | `/api/runs?limit=&include_hidden=` | Historial con `progress` y flag `hidden` |
| POST | `/api/runs/{run_id}/hide` | Ocultar ejecución de vistas por defecto |
| POST | `/api/runs/{run_id}/unhide` | Restaurar ejecución oculta |
| POST | `/api/prompts/{id}/execute` | Ejecutar un prompt activo (modo según `type`) |

## Live test (un prompt, tiempo real)

| Método | Ruta | Descripción |
|---|---|---|
| POST | `/api/live/test/estimate` | Coste estimado (sin crear prompt ad-hoc en DB) |
| POST | `/api/live/test` | Lanzar test en background |
| GET | `/api/live/test/{run_id}?prompt_id=` | Progreso + `result` (detail) cuando termina |

### POST /api/live/test/estimate

```json
{ "prompt_id": "be_001" }
```

Ad-hoc (solo estimación, no persiste):

```json
{
  "text": "¿Mejores plataformas freelance tech en España?",
  "type": "both",
  "cluster": "backend",
  "mode": "all"
}
```

### POST /api/live/test

Mismo body + `"save_as": "candidate"` (`candidate` | `active` | `discard`).

Respuesta: `{ "status": "started", "run_id", "prompt_id", "created", "mode", "estimate" }`.

Errores: **409** corrida en curso, **422** budget o validación.

### GET /api/live/test/{run_id}

Con `prompt_id` en query devuelve `result` (mismo shape que `/api/prompts/{id}/detail`) cuando `status` es terminal.

### POST /api/runs/estimate

```json
{ "mode": "all", "scope": "all" }
{ "mode": "serp", "scope": "cluster", "cluster": "frontend" }
{ "mode": "llm", "scope": "prompts", "prompt_ids": ["be_001"] }
```

Respuesta (campos clave):

```json
{
  "n_prompts": 142,
  "n_serp_calls": 99,
  "n_llm_calls": 196,
  "cost_estimated_usd": 7.26,
  "monthly_spent_usd": 7.18,
  "monthly_budget_usd": 100,
  "monthly_remaining_usd": 92.82,
  "within_monthly_budget": true,
  "can_start": true
}
```

### POST /api/runs/start

Mismo body que `estimate` + `"force": true`. Devuelve `run_id` y lanza en background. Error **409** si ya hay una corrida en curso. Error **422** si supera `MONTHLY_BUDGET_USD`.

### GET /api/runs/{run_id}

Incluye `progress` (0–1), `n_serp_planned`, `n_llm_planned`, `in_progress`.

## Research (Investigar unificado)

| Método | Ruta | Descripción |
|---|---|---|
| POST | `/api/research/discover` | Labs + Mentions + SERP landscape + reverse prompts → preview persistido |
| GET | `/api/research/sessions` | Listar sesiones recientes (`?cluster=`) |
| GET | `/api/research/sessions/{id}` | Recuperar preview (keywords, landscape, prompt_suggestions) |
| POST | `/api/research/generate` | Generar candidatos desde keywords y/o propuestas seleccionadas |
| POST | `/api/research/competitors/confirm` | Persistir dominios del landscape en inbox de competidores |

### POST /api/research/discover

```json
{
  "seed": "contratar desarrollador react freelance",
  "cluster": "frontend",
  "limit": 50,
  "strategy": "focused",
  "deep_serp": false
}
```

Respuesta incluye `candidates` (keywords), `landscape` (paid/organic/PAA/competitors) y `prompt_suggestions` (catálogo + propuestas).

### POST /api/research/generate

```json
{
  "session_id": "uuid",
  "cluster": "frontend",
  "keywords": ["keyword 1"],
  "proposals": [
    {"kind": "proposed", "role": "main", "chat": "¿…?", "serp": "…", "source_keyword": "…"}
  ]
}
```

### POST /api/research/competitors/confirm

```json
{ "session_id": "uuid", "domains": ["rival.com"], "status": "discovered" }
```

## Prompts

| Método | Ruta | Descripción |
|---|---|---|
| GET | `/api/prompts?status=&cluster=` | Listado |
| GET | `/api/prompts/candidates` | Candidatos pendientes |
| GET | `/api/meta/clusters` | Catálogo (id, label, terms, prompt_count) |
| POST | `/api/meta/clusters` | Crear cluster |
| PUT | `/api/meta/clusters/{id}` | Editar label, terms, sort_order |
| DELETE | `/api/meta/clusters/{id}` | Borrar (prompts → Sin cluster) |
| GET | `/api/prompts/{id}/detail` | SERP + LLM detalle |
| POST | `/api/prompts` | Crear prompt/candidato |
| PATCH | `/api/prompts/{id}` | Editar `text`, `type`, `cluster` (parcial) |
| POST | `/api/prompts/bulk-type` | Cambiar tipo en lote `{ prompt_ids, type }` (máx. 200) |
| POST | `/api/prompts/generate` | *(legacy)* Generar candidatos por cluster |
| POST | `/api/prompts/{id}/promote` | Candidato → active |
| POST | `/api/prompts/{id}/archive` | Archivar |

## Competidores

| Método | Ruta | Descripción |
|---|---|---|
| GET | `/api/competitors?status=&cluster=` | Listado (discovered/tracked/ignored) |
| POST | `/api/competitors` | Alta manual `{ domain, name?, status?, cluster? }` |
| GET | `/api/competitors/new?limit=&offset=&q=&cluster=` | Descubiertos paginados (`items`, `total`, `limit`, `offset`) |
| GET | `/api/competitors/kpis` | KPIs marca vs competencia (semana última) |
| POST | `/api/competitors/discover/estimate` | Estimar coste de descubrimiento externo |
| POST | `/api/competitors/discover` | Preview candidatos (interno + externo opcional, no persiste) |
| POST | `/api/competitors/discover/confirm` | Persistir dominios seleccionados `{ domains, status?, cluster? }` |
| GET | `/api/competitors/series?weeks=&domains=` | Multi-serie SoV marca vs tracked (chart) |
| GET | `/api/competitors/playbook?domain=&limit=` | Gaps donde gana el rival (+ menciones) |
| GET | `/api/competitors/export.csv?status=` | CSV competidores |
| GET | `/api/competitors/{domain}?weeks=` | Detalle: serie temporal + menciones en prompts |
| POST | `/api/competitors/{domain}` | Actualizar status/nombre |

### Descubrimiento

```json
POST /api/competitors/discover
{
  "cluster": "frontend",
  "seed_keyword": "react freelance",
  "include_external": false,
  "limit": 30
}
```

Respuesta: `{ candidates: [{ domain, citations, sources, clusters }], cost_usd, ... }`

```json
POST /api/competitors/discover/confirm
{ "domains": ["rival.example", "northstar.example"], "status": "tracked", "cluster": "frontend" }
```

## Reports / executive / canal

| Método | Ruta | Descripción |
|---|---|---|
| GET | `/api/reports/weekly?week=` | Informe semanal (legacy wrapper) |
| GET | `/api/reports/executive?grain=week\|month&period=` | Informe ejecutivo + targets + forecast |
| GET | `/api/reports/forecast?periods=&horizon=` | Forecast lineal Citation SoV / brand visibility |
| GET | `/api/prompts/export.csv` | CSV prompts |
| GET | `/api/prompts/duplicates` | Grupos de texto duplicado |
| POST | `/api/prompts/{id}/duplicate` | Clonar prompt |
| GET | `/api/gaps/export.csv` | CSV gaps |

## Meta / integración

| Método | Ruta | Descripción |
|---|---|---|
| GET | `/api/meta/integration` | Catálogo REST + tools MCP + snippets Cursor/curl |
| POST | `/mcp` | MCP Streamable HTTP (read-only). Ver [`MCP.md`](MCP.md) |

## CORS

Solo si `CORS_ORIGINS` está definido (lista separada por comas). Detrás del proxy same-origin no hace falta.
