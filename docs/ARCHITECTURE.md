# Arquitectura

## Visión general

```
┌─────────────┐     ┌──────────────────┐     ┌──────────────┐
│ clusters DB │────▶│  Runner (run.py) │────▶│ PostgreSQL 16│
│ prompts     │     │  research.py     │     │  (aeo-pg-data)│
│ prompts.yaml│     │  dfs_client      │     └──────┬───────┘
└─────────────┘     └────────┬─────────┘            │
                             │ DataForSEO           │
         ┌───────────────────┼───────────────────┐  │
         ▼                   ▼                   ▼  ▼
  ┌─────────────┐    ┌─────────────┐    ┌──────────────────┐
  │ SERP + AIO  │    │ LLM Responses│    │ FastAPI          │
  │ Labs/Mentions│    │              │    │ runs + research  │
  └─────────────┘    └─────────────┘    └────────┬─────────┘
                                                  │
                                           ┌──────▼───────┐
                                           │ React SPA    │
                                           │ 4 tabs       │
                                           └──────────────┘
```

SQLite (`DB_PATH`) se usa **solo en tests unitarios** locales.

## Servicios Docker

| Servicio | Puerto host | Rol |
|---|---|---|
| `postgres` | — (interno) | PostgreSQL 16, volumen `aeo-pg-data` |
| `app` | `AEO_API_PORT` (8100) | API, migraciones, runner, supercronic |
| `web` | `AEO_WEB_PORT` (8180) | nginx → proxy API (perfil `ui` / prod) |
| `backup` | — | Sidecar cron → `pg_dump` → S3/R2 (opcional) |


## Pipeline de ingesta

### Modos (`python -m aeo.run` / API `/api/runs/*`)

| Modo | `run_id` (cron) | Qué ingiere |
|---|---|---|
| `serp` | `serp-YYYY-MM-DD` | `serp_aio` + `serp_organic` |
| `llm` | `llm-YYYY-Www` | `llm_responses` |
| `all` | `YYYY-Www` | SERP + LLM en una corrida |

Corridas **manuales** (UI/API): `*-manual-YYYYMMDD-HHMMSS-{id}` — no colisionan con cron.

### Alcance (scope)

| Scope | Filtro |
|---|---|
| `all` | Todos los prompts `active` |
| `cluster` | Prompts activos del cluster |
| `prompts` | Lista explícita de `prompt_ids` |

### Cron automático (contenedor)

- **Semanal full:** `RUN_CRON_WEEKLY` (default lunes 06:00 UTC) → `aeo.run --mode all --schedule weekly` → run_id `YYYY-Www`
  - **Convención A:** el lunes mide la **semana ISO ya cerrada** (lun–dom previos), no la ISO en curso. Ejemplo: ejecución `2026-09-14` (inicio ISO W38) → `run_id` y agregación `2026-W37`. `snapshot_date` de las filas = lunes de esa semana medida.
- **Mensual primario:** último día del mes (`RUN_CRON_MONTHLY_PRIMARY`, cron `28-31` + no-op) → `monthly-YYYY-MM`
- **Mensual fallback:** día 1 (`RUN_CRON_MONTHLY_FALLBACK`) → `monthly-YYYY-MM-fallback` del mes anterior (MoM usa primario si está ok/partial; si no, fallback)

Editable en Sistema (`system_config`); supercronic se recarga al guardar.

### Corridas bajo demanda

`run_controller.py` lanza `run_pipeline` en background. Progreso en `runs.n_serp_calls` / `n_llm_planned` pollable vía `/api/runs/active`.

### Investigar (research)

1. `POST /api/research/discover` — keyword semilla → Labs suggestions + related + LLM Mentions + SERP landscape (orgánico/paid/PAA)
2. OpenRouter (barato) → prompt principal + relacionados; match contra catálogo
3. Preview unificado persistido en `research_sessions` (`candidates` + `landscape` + `prompt_suggestions`)
4. `POST /api/research/generate` — keywords y/o propuestas → candidatos
5. Opcional: `POST /api/research/competitors/confirm` desde dominios del landscape
3. `POST /api/research/generate` — reformulación LLM → candidatos en `prompts`

### Parsers

- `serp_aio.py` — AI Overview, referencias, competidores, orgánico depth 20
- `llm_responses.py` — ChatGPT + Perplexity, menciones vs citaciones
- `disambiguation.py` — filtra falsos positivos de la marca

## Modelo de datos

### Tablas principales

| Tabla | Contenido |
|---|---|
| `prompts` | Catálogo (active / candidate / archived), `source_keyword`, `intent` |
| `clusters` | Catálogo CRUD (label, terms_json) |
| `runs` | Corridas (`mode`, costes, status, progreso planificado) |
| `research_sessions` | Previews de Investigar (keywords + landscape + prompt_suggestions) |
| `serp_aio` | Presencia AIO, citaciones, texto, competidores |
| `serp_organic` | Top-20 orgánico por prompt (classic SoV) |
| `llm_responses` | Respuestas por motor |
| `competitors` | Dominios descubiertos / tracked / ignored |

### Vistas analíticas

| Vista | Uso |
|---|---|
| `sov_weekly` | Presence + citation share AEO (dedup diario SERP) |
| `serp_sov_weekly` | Classic SERP SoV por dominio/cluster |
| `aio_organic_overlap` | Dominios citados en AIO vs rank orgánico |
| `competitor_sov_weekly` | SoV competidores |

## Métricas

### Jerarquía (estables vs sensibles al set)

**Primarios (capa ejecutiva)** — alineados al digest AEO de competencia + win-back VP:

- **Visibilidad de marca** (`brand_visibility_rate`) — Σ visible / Σ prompts across engines (General); por motor en `engines[].presence_rate`
- **Cuota de voz (menciones)** (`mention_share_of_voice`) — menciones_marca / (marca + competidores en `competitors_json`)
- **AEO citation SoV** (`share_of_voice` / alias `citation_share_of_voice`) — share de citaciones de la marca vs todos los dominios citados (AIO + LLM); north star contenido citable
- **Gap vs rival** — `brand_share − top_rival_share` (pp)

**Diagnóstico**:

- **Classic SERP SoV** — `(21 - rank) × ai_search_volume` por dominio en top-20; relativa/trend, no el «General» del digest AEO
- **AIO availability** (`aio_present_rate`) — bloque AIO mostrado por Google / N SERP
- **Brand citation in AIO** (`serp_citation_rate`) — marca citada en AIO / N SERP
- **Brand presence in engine** — cita o mención de la marca / N de ese motor
- **LLM mention·citation rates** — `señal / N` respuestas
- Al añadir prompts sin señal todavía, estos rates pueden bajar sin que empeore la visibilidad real
- El payload incluye `prompt_set` y `data_health` (cobertura planned/done, `using_partial`, frescura, comparabilidad)
- **Prompt movers** — `GET /api/kpis/prompt-movers`: top ganancias/caídas de presencia por prompt vs corrida ok anterior

### `latest_run` (híbrido)

- Por defecto prefiere corridas `status=ok` (SERP y LLM por separado).
- Con `allow_partial=true` (o si no hay `ok`) cae a `ok|partial` y marca `data_health.using_partial`.
- Gaps y KPIs usan el mismo par SERP+LLM para evitar “Brand 100% vs gaps 0%”.
- CTE LLM vacía en gaps usa `WHERE FALSE` (PostgreSQL-safe; `WHERE 0` falla por tipo).
- En scope Comparar la UI no llama gaps (pertenecen a una corrida individual).

### Like-for-like (Comparar)

`GET /api/kpis/compare` calcula:

- `a` / `b` — KPIs del set completo de cada run (salud absoluta)
- `deltas` — **like-for-like**: solo prompts con snapshot en ambos runs
- `deltas_full` — resta naive del set completo (composition-sensitive)
- `like_for_like` — tamaños de intersección (`serp_shared`, `only_in_a`, `only_in_b`)
- `compatible` / `confidence` — `comparable` | `weak` | `incomparable` según overlap

Archivar un prompt no reescribe el historial; solo deja de entrar en corridas futuras.

### AEO (detalle)

- **AIO availability** — % prompts con bloque AIO de Google
- **Brand presence / citation** — señal de la marca (mención o cita) según motor
- **Citation SoV** — share of voice de citaciones de la marca vs competidores
- **Mention vs citation** — mención en texto vs fuente enlazada

### Classic SERP SoV

Ponderación: `(21 - rank) × ai_search_volume` por dominio en top-20.  
Métrica **relativa/trend**, no cuota de mercado absoluta.

## Taxonomía de prompts

Catálogo vivo en SQLite (`clusters` + `prompts`). `prompts.yaml` es semilla inicial. Tipos: `serp`, `chat`, `both`. Escala objetivo: **200–500** prompts activos.

## Presupuesto

| Variable | Default | Rol |
|---|---|---|
| `MONTHLY_BUDGET_USD` | 100 | Gate duro en `/api/runs/start` |
| `WEEKLY_BUDGET_EUR` | 25 | Warning en estimate |
| `DAILY_BUDGET_EUR` | 5 | Guard corridas SERP (cron/CLI) |

Estimación pre-run: `plan_run()` + `POST /api/runs/estimate`. Gasto mensual acumulado desde tabla `runs`.

## Frontend

Cuatro pestañas:

1. **Visibilidad** — KPIs, clusters, SerpSovChart, SovChart, gaps, resumen competidores
2. **Competidores** — investigar, añadir, monitorizar, detalle (SoV + menciones)
2. **Detalle prompts** — matriz visibilidad SERP/LLM por prompt
3. **Prompts** — CRUD clusters, Investigar, candidatos, prompts activos
4. **Corridas** — estimate, lanzar, progreso, historial

Proxy Vite → API configurado en `web/vite.config.ts` leyendo `AEO_API_PORT` del `.env` raíz.
