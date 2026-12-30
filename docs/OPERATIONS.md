# Operaciones

## Deploy

El código va horneado en las imágenes: **editar un fichero no cambia producción hasta reconstruir**.

```bash
docker compose --profile ui up -d --build
curl -sf http://127.0.0.1:${AEO_API_PORT:-8100}/health
```

**Deploy con corrida activa:** el recreate del contenedor mata el worker. Al arrancar, la API libera **todos** los `running` como `aborted` (no solo stales). Preferible abortar desde la UI antes del deploy si quieres un cierre limpio; si no, usa **Continuar faltantes** o **Reiniciar de 0** tras el deploy.

### Ciclo de vida de corridas (UI / API)

| Acción | Cuándo | Efecto |
|---|---|---|
| **Abortar** | Run `running` (vivo o huérfano) | `POST /api/runs/{id}/abort` → status `aborted` |
| **Continuar faltantes** | `partial` / `error` / `aborted` | Nuevo run de auditoría; **ingesta en el run raíz** (diario/original). Auto-retry in-process hasta `RUN_AUTO_RETRY_MAX` (default 3) |
| **Reiniciar de 0** | mismo | Nuevo run con el alcance planificado original (`source_run_id`); no borra datos del padre |
| Stale lease | Sin heartbeat > `RUN_STALE_MINUTES` (default 30) | `partial` al llamar `/active`, al lanzar otra corrida, o en `batch_serp` |

Paralelismo in-run (una sola corrida activa): `SERP_CONCURRENCY` (default 2), `LLM_CONCURRENCY` (default 2), `LLM_GEMINI_CONCURRENCY` (default 1). El poll SERP estándar refresca heartbeat cada ~30s de cola; tras agotar el budget se extiende una vez el mismo `task_id` (sin re-post). Tras el primer pase, se reintentan solo los **pares** `(prompt, engine)` faltantes hasta `RUN_AUTO_RETRY_MAX` (errores permanentes como `40501` no se reintentan). Los runs hijo (`source_run_id` set) no compiten en `latest_run` / KPIs.

### Modelos LLM DataForSEO

| Env | Default | Notas |
|---|---|---|
| `LLM_CHATGPT_MODEL` | `gpt-4.1` | Debe existir en `GET …/chat_gpt/llm_responses/models` (gpt-4o ya no está en la cuenta) |
| `LLM_GEMINI_MODEL` | `gemini-2.5-flash` | Validado en preflight contra el endpoint models |
| Perplexity | `sonar` | Fijo en código |

### Códigos DFS frecuentes

| Código | Clase | Comportamiento |
|---|---|---|
| `40501` | permanente (`invalid_model`) | Abort/preflight o no auto-retry |
| `50301` / `40202` | rate_limit | Backoff exponencial en cliente + cool-down global |
| `40101` | transient | 1 reintento corto |
| `40106` | partial_ok | Se acepta si hay `result` usable |

## Workflows de desarrollo

### Dev Docker + Vite (recomendado)

```bash
./scripts/dev-docker.sh
```

1. Levanta `app` en Docker (código montado desde `./app/aeo`)
2. Sincroniza `/tmp/aeo-smoke-live.db` → volumen Docker
3. Arranca Vite en `AEO_VITE_PORT` (5180)

### Dev local (sin Docker)

```bash
./scripts/dev.sh
```

API uvicorn local + misma DB + Vite.

### Puertos

Definidos en `.env` (ver `.env.example`):

| Variable | Default | Evita conflicto con |
|---|---|---|
| `AEO_API_PORT` | 8100 | otros APIs en 8000 |
| `AEO_WEB_PORT` | 8180 | otros front en 8080 |
| `AEO_VITE_PORT` | 5180 | otros Vite en 5173 |

## Migración de clusters (taxonomía H2)

Para pasar de clusters legacy o de roles (`full-stack-developer`, etc.) a las 11 categorías
top-level (`software-engineering`, `otros`, …, `brand`, `genericos`):

```bash
cd app

# 1) Seed roadmap (preserva brand + genericos)
python -m aeo.roadmap_seed --apply --keep brand genericos

# 2) Consolidar prompts/clusters según cluster_taxonomy.yaml
python -m aeo.cluster_consolidate --dry-run
python -m aeo.cluster_consolidate --apply

# Opcional: reescribir cluster en histórico SERP/LLM para SoV limpio
python -m aeo.cluster_consolidate --apply --backfill-facts

# Atajo: seed + consolidate
python -m aeo.roadmap_seed --apply --consolidate --backfill-facts
```

`prompts.yaml` solo semilla `brand` y `genericos`; el resto de clusters legacy se migran vía
`legacy_mappings` en `cluster_taxonomy.yaml` o se eliminan en consolidate.

## Corridas de ingesta

### Live test (un prompt, tiempo real)

Tab **Live test** o API:

```bash
# Estimar
curl -X POST http://127.0.0.1:8100/api/live/test/estimate \
  -H 'Content-Type: application/json' \
  -d '{"text":"¿Mejores plataformas freelance tech?","type":"both","cluster":"backend"}'

# Ejecutar prompt existente
curl -X POST http://127.0.0.1:8100/api/live/test \
  -H 'Content-Type: application/json' \
  -d '{"prompt_id":"be_001"}'

# Poll + resultados
curl "http://127.0.0.1:8100/api/live/test/{run_id}?prompt_id=be_001"
```

Guía completa: [GUIDE.md](GUIDE.md).

### Dashboard (corridas masivas)

Tab **Ejecuciones** en http://localhost:5180:

1. Elige **modo** (`serp` / `llm` / `all`) y **alcance** (`all` / `cluster` / `prompts concretos`)
2. **Estimar coste** — revisa budget mensual antes de ejecutar
3. **Ejecutar** — corrida en background con barra de progreso

En **Visibilidad** y **Detalle prompts**, el selector de vista unifica KPIs, Gaps y tablas:
- **Última ejecución** (recomendado)
- **Semana**
- **Ejecución concreta** (con opción ocultar/mostrar)
- **Comparar** dos ejecuciones (deltas en KpiBar)

### Ocultar ejecuciones rotas

Las ejecuciones con datos corruptos o incompletos pueden ocultarse desde el selector de vista o el historial de Ejecuciones. Las ocultas no cuentan como "última ejecución" en KPIs/Gaps.

### SERP en batches (dev / pre-deploy)

Si apagas el equipo a mitad de una corrida, libera el lock y reanuda por cluster:

```bash
# Ver qué quedaría por ejecutar (sin gastar)
docker compose exec app python -m aeo.batch_serp --dry-run

# Ejecutar cluster a cluster (~7 prompts/batch), saltando lo ya ingerido hoy
./scripts/run_serp_batches.sh

# Solo un cluster
./scripts/run_serp_batches.sh --cluster backend

# Trocear clusters grandes
./scripts/run_serp_batches.sh --max-batch-size 5
```

Al arrancar la API (y al comprobar si hay una corrida en curso), las filas `running` **sin heartbeat** durante más de `RUN_STALE_MINUTES` (default **60**) pasan a `partial`. El lease usa `last_progress_at` (actualizado en cada prompt OK o error), no la duración total desde `started_at`: una corrida larga y sana no se corta solo por superar 15–60 minutos de wall-clock.

Si el proceso muere, tras el TTL sin progreso verás `error_summary` del tipo «no progress heartbeat…». Los fallos por prompt se guardan en `run_prompt_errors` y aparecen en la UI (Ver cobertura / detalle del run).

**Reintentar faltantes** crea un **nuevo** `*-manual-*` con `source_run_id` apuntando al padre (no reanuda el mismo `run_id`). El plan de prompts queda en `planned_prompt_ids` para que la cobertura no invente el catálogo completo.

### API bajo demanda

```bash
# Estimar (sin gastar)
curl -X POST http://127.0.0.1:8100/api/runs/estimate \
  -H 'Content-Type: application/json' \
  -d '{"mode":"all","scope":"all"}'

# Lanzar
curl -X POST http://127.0.0.1:8100/api/runs/start \
  -H 'Content-Type: application/json' \
  -d '{"mode":"serp","scope":"cluster","cluster":"frontend","force":true}'

# Progreso
curl http://127.0.0.1:8100/api/runs/active
curl http://127.0.0.1:8100/api/runs/{run_id}
```

Las corridas manuales usan `run_id` con prefijo `*-manual-*` y no bloquean el cron automático.

### Cron automático (contenedor)

| Slot | Config key | Default | Command |
|---|---|---|---|
| Semanal full (SERP+LLM) | `RUN_CRON_WEEKLY` / `run_cron_weekly` | `0 6 * * 1` (lunes 06:00 UTC) | `aeo.run --mode all --schedule weekly` |
| Mensual primario | `run_cron_monthly_primary` | `0 6 28-31 * *` (solo último día) | `aeo.run --mode all --schedule monthly-primary` |
| Mensual fallback | `run_cron_monthly_fallback` | `0 6 1 * *` | `aeo.run --mode all --schedule monthly-fallback` |
| Informe semanal Slack/email | `run_cron_weekly_report` | `0 9 * * 1` | `aeo.weekly_report --send` (requiere `AEO_WEEKLY_REPORT_SEND=true`) |

Los crons se pueden editar en **Sistema**; al guardar se regenera `/tmp/crontab` y se recarga supercronic (sin reiniciar el contenedor). El entrypoint también escribe el crontab desde `system_config` (fallback a env). El fichero estático `app/crontab` es solo plantilla; la fuente de verdad es `aeo.schedule.write_crontab`.

Run IDs canónicos: `YYYY-Www` (semana ISO **cerrada** — convención A: el lunes mide la semana anterior), `monthly-YYYY-MM`, `monthly-YYYY-MM-fallback`.

Auditoría de etiquetas (solo lectura, antes de backfill histórico):

```bash
docker compose exec app python -m aeo.week_label_audit
docker compose exec app python -m aeo.week_label_audit --json
```

Huecos / recuperación: `GET /api/runs/schedule-gaps` y la sección «Recuperación de análisis» en Ejecuciones.

Tras cambiar solo `.env` (sin UI), reinicia el contenedor:

```bash
docker compose up -d --force-recreate app
```

### Completa manual (script)

```bash
./scripts/run_live_full.sh
# DB_PATH=/tmp/aeo-smoke-live.db por defecto
# Log: /tmp/aeo-run-YYYYMMDD-HHMMSS.log
```

### Por modo / cluster (CLI)

```bash
docker compose exec app python -m aeo.run --mode serp --force
docker compose exec app python -m aeo.run --mode llm --force
docker compose exec app python -m aeo.run --mode all --cluster frontend --force
docker compose exec app python -m aeo.run --mode all --prompt-ids be_001,fe_001 --force
```

### Smoke (5 prompts)

```bash
./scripts/run_live_smoke.sh
# IDs: be_001, da_002, gl_003, fe_001, cy_002
```

### Variables de ingesta y presupuesto

| Variable | Default | Notas |
|---|---|---|
| `MONTHLY_BUDGET_USD` | 100 | **Gate principal** para `/api/runs/start` |
| `WEEKLY_BUDGET_EUR` | 25 | Warning en estimate (~$27/semana) |
| `DAILY_BUDGET_EUR` | 5 | Límite corridas modo `serp` |
| `SERP_METHOD` | `standard` | `live` = más caro (~3×), más rápido |
| `RUN_STALE_MINUTES` | 60 | Libera `running` → `partial` solo si no hay heartbeat de progreso |
| `DB_PATH` | `/data/aeo.db` en Docker | `/tmp/aeo-smoke-live.db` en local |

### Costes orientativos (DataForSEO)

| Escala | SERP diario (standard) | LLM semanal | Total/mes aprox. |
|---|---|---|---|
| 140 prompts | ~$3.5/mes | ~$27/semana → ~$115/mes | ~$120 |
| 350 prompts | ~$9/mes | ~$67/semana → ~$290/mes | ~$300 |

Con `MONTHLY_BUDGET_USD=100` caben ~14 corridas full de 140 prompts/mes. Ajusta el budget o usa `SERP_METHOD=standard` + cron desacoplado (SERP diario barato + LLM semanal).

## Investigar (research)

Tab **Prompts** → sección Investigar:

1. Keyword semilla + cluster destino → **Investigar**
2. Preview con score, AI vol, fuentes (suggestions / related / llm_mentions)
3. Seleccionar keywords → **Generar prompts** → promover candidatos

Sesiones persistidas en `research_sessions` (recuperables al recargar).

## Migrar SQLite → PostgreSQL

Para importar histórico desde un `aeo.db` local o backup:

```bash
docker compose cp /tmp/aeo-smoke-live.db app:/tmp/aeo.db
docker compose exec app python -m aeo.migrate_sqlite \
  --source /tmp/aeo.db \
  --target "$DATABASE_URL"
docker compose exec app python -m aeo.migrate_sqlite --target "$DATABASE_URL" --verify-only
```


## QA

CI en GitHub Actions corre pytest + vitest + build en cada push/PR a main.

```bash
# Unit tests
cd app && .venv/bin/python3 -m pytest tests/ -q

# Smoke + API (sin live)
SMOKE_SKIP_LIVE=1 app/.venv/bin/python3 scripts/smoke_test.py

# Build front
cd web && npm run build
```

## CLI prompts (en contenedor)

```bash
docker compose exec app python -m aeo.prompts import
docker compose exec app python -m aeo.prompts list --status active
docker compose exec app python -m aeo.run --mode serp
```

## Troubleshooting

### Docker daemon no responde

Abrir Docker Desktop y esperar a que el icono esté estable.

### Dashboard vacío pero API con datos

1. Confirmar proxy Vite → `AEO_API_PORT` correcto
2. Migrar datos con `migrate_sqlite` si vienes de SQLite local
3. Classic SERP chart: seleccionar cluster con datos orgánicos

### Corrida abortada por budget

- Revisar `MONTHLY_BUDGET_USD` y gasto acumulado en tab Corridas
- `GET /api/runs/estimate` muestra `monthly_spent_usd` y `monthly_remaining_usd`

### Otra corrida ya en curso (409)

Solo una corrida manual a la vez. Espera a que termine o consulta `GET /api/runs/active`.

### 401 DataForSEO

- Usar **API password**, no contraseña de cuenta web
- `docker compose exec app python -m aeo.dfs_client --ping`

### `localhost:8100` vs `127.0.0.1:8100`

Vite escucha en `127.0.0.1`. Usar `http://localhost:5180` para el dashboard.

### Backup S3

Configurar `S3_*` en `.env` o parar el servicio `backup` en dev:

```bash
docker compose stop backup
```

Backups usan `pg_dump -Fc` (no copia de fichero `.db`).

### Restore manual

```bash
docker compose exec -T postgres pg_restore -U aeo -d aeo --clean --if-exists < backup.dump
```

## Logs

| Qué | Dónde |
|---|---|
| Corrida manual (script) | `/tmp/aeo-run-*.log` |
| Corrida manual (UI/API) | `docker compose logs app -f` |
| API Docker | `docker compose logs app -f` |
| Vite | terminal de `dev-docker.sh` |
