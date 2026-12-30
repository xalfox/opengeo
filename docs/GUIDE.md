# Guía de uso — OpenGEO

Manual operativo para operadores de la instalación.

## Qué es

OpenGEO mide la visibilidad de tu marca en:

- **Google AI Overviews** (SERP + citaciones)
- **LLM** (ChatGPT, Perplexity vía DataForSEO)
- **SERP orgánico clásico** (top-20, SoV ponderado)

Datos en **PostgreSQL**, dashboard en React, ingesta vía DataForSEO.

## Acceso

| Entorno | URL |
|---|---|
| **Producción** | tu dominio de despliegue |
| Local Docker | http://127.0.0.1:8180 |
| Dev Vite (hot reload) | http://localhost:5180 |
| API health (vía web) | `<tu-dominio>/health` |

No hay contraseña por defecto. En una instalación vacía, la UI pide crear el primer administrador y muestra un **código de recuperación** una sola vez. Guárdalo fuera de la aplicación. Si pierdes el acceso: login → «Recuperar acceso» o `AEO_RECOVERY_CODE` en el servidor.

El código no aparece en logs ni en `/api/auth/login-hints`.

### Onboarding (primera vez)

Tras entrar, el dashboard se bloquea hasta completar:

1. Crear o cambiar credenciales y guardar el código de recuperación
2. Marca y dominio
3. Confirmar mercado base
4. Al menos un competidor
5. DataForSEO, o modo demo sin consultas de pago

Presupuestos, alertas, usuarios y mercados extra siguen en **Sistema**.

## Tabs del dashboard

| Tab | Para qué |
|---|---|
| **Visibilidad** | KPIs, SoV semanal, gaps, resumen competidores |
| **Competidores** | KPIs marca vs rival, trackeados, inbox descubiertos, alta, detalle SoV/menciones |
| **Detalle prompts** | Matriz prompt × motor con señales |
| **Prompts** | CRUD, investigación (research), candidatos |
| **Ejecuciones** | Corridas masivas con estimación de coste |
| **Live test** | Probar **un prompt en vivo** y ver resultados al instante |

## Live test (verificación en tiempo real)

Usa el tab **Live test** cuando quieras validar una pregunta antes de meterla en el monitor semanal.

### Flujo recomendado

1. Elige **Prompt activo existente** o **Texto ad-hoc**
2. Para ad-hoc: cluster, tipo (`serp` / `chat` / `both`) y qué hacer tras el test
3. **Estimar coste** — revisa budget mensual
4. **Lanzar test en vivo** — barra de progreso cada 2 s
5. Al terminar: respuesta AIO, referencias, menciones/citas LLM con highlight de la marca

### Opciones ad-hoc

| Tras el test | Efecto |
|---|---|
| Guardar como candidato | Queda en Prompts → candidatos (promover cuando quieras) |
| Guardar como activo | Entra directo al monitor |
| Descartar | Se archiva automáticamente al completar |

### API equivalente

```bash
# Estimar (sin gastar)
curl -X POST http://127.0.0.1:8100/api/live/test/estimate \
  -H 'Content-Type: application/json' \
  -d '{"text":"¿Mejores plataformas freelance tech en España?","type":"both","cluster":"backend"}'

# Lanzar
curl -X POST http://127.0.0.1:8100/api/live/test \
  -H 'Content-Type: application/json' \
  -d '{"prompt_id":"be_001","save_as":"candidate"}'

# Poll + resultados
curl "http://127.0.0.1:8100/api/live/test/{run_id}?prompt_id=be_001"
```

### Coste orientativo (1 prompt)

| Tipo | Llamadas | Coste aprox. |
|---|---|---|
| `serp` | 1 SERP | ~$0.002 |
| `chat` | 2 LLM | ~$0.04 |
| `both` | 1 SERP + 2 LLM | ~$0.05 |

Solo **una corrida manual** a la vez (409 si hay otra en curso).

## Cómo añadir prompts

### 1. Desde el dashboard (manual)

Tab **Prompts** → formulario inferior:

- Texto de la pregunta (como la haría un usuario en ChatGPT o Google)
- Cluster destino
- Tipo: `serp`, `chat` o `both`
- Estado: activo o candidato

Los IDs manuales se generan como `man_{cluster}_001`.

Para **corregir** un prompt existente: botón **Editar** (texto, tipo, cluster). Para cambiar el tipo de muchos a la vez: filtra por tipo/cluster, selecciona filas y usa **Cambiar tipo a…**. El cambio de tipo solo afecta corridas futuras.

### 2. Live test → candidato → promover

1. Tab **Live test** con texto ad-hoc
2. Tras el test, guardar como **candidato**
3. Tab **Prompts** → revisar candidatos → **Promover**

Opcional: marcar **Ejecutar al promover** para ingestar en el acto.

### 3. Investigar keywords (research)

Tab **Prompts** → sección **Investigar**:

1. Keyword semilla + cluster (+ opcional **Deep SERP** sobre top 3 KWs)
2. DataForSEO Labs + LLM Mentions + **SERP landscape** (orgánico + paid + PAA) → preview
3. OpenRouter propone **prompt principal + relacionados** y cruza el **catálogo** existente
4. Seleccionar keywords y/o propuestas → **Generar prompts** → promover los buenos
5. Opcional: marcar dominios del landscape → **Añadir al inbox** de competidores

Requiere `OPENROUTER_API_KEY` en `.env` para reformulación y reverse prompts (si falta, usa fallbacks).

### 4. Seed YAML (bootstrap / sync)

Los ~140 prompts iniciales viven en `app/config/prompts.yaml`.

```bash
# Import inicial (solo si tabla vacía)
docker compose exec app python -m aeo.prompts import --if-empty

# Sync: upsert desde YAML + archivar activos manual que ya no están en YAML
docker compose exec app python -m aeo.prompts sync
```

Estructura YAML:

```yaml
clusters:
  - id: backend
    label: Backend
    terms: [backend, api, node]
    prompts:
      - id: be_001
        text: "¿Cómo contratar desarrolladores backend freelance?"
        type: both
        ai_search_volume: 1200
```

Tipos válidos: `serp`, `chat`, `both`.

### 5. API REST

```bash
curl -X POST http://127.0.0.1:8100/api/prompts \
  -H 'Content-Type: application/json' \
  -d '{
    "cluster": "frontend",
    "text": "¿Dónde encontrar desarrolladores React freelance?",
    "type": "both",
    "status": "candidate"
  }'
```

Promover: `POST /api/prompts/{id}/promote`

## Corridas programadas

| Job | Cron default | Qué ingiere |
|---|---|---|
| Semanal full | Lunes 06:00 UTC | SERP + LLM, todos los prompts activos (`YYYY-Www`) |
| Mensual primario | Último día 06:00 UTC | Full → `monthly-YYYY-MM` |
| Mensual fallback | Día 1 06:00 UTC | Full del mes anterior → `monthly-YYYY-MM-fallback` |

Editable en **Sistema**. Recuperación de huecos en **Ejecuciones**. Corridas ad-hoc: tab Ejecuciones o CLI `python -m aeo.run --mode all --force`.

## Selector de vista (scope)

En Visibilidad y Detalle:

- **Última ejecución (completa)** — por defecto: última corrida `ok` (SERP + LLM híbridos). Recomendado para operativa diaria.
- **Última disponible** — incluye `partial` con badge de advertencia (`allow_partial=true`).
- **Semana** — agregado por semana ISO (`YYYY-Www`). Convención A: el run semanal del lunes etiqueta la **semana ISO ya cerrada** (misma etiqueta en `run_id` y en KPIs). Para forzar una semana concreta en API/MCP usa `week=YYYY-Www` **sin** `latest_run=true` (`latest_run` tiene prioridad y ignora `week`).
- **Ejecución concreta** — debug / comparar runs
- **Comparar** — deltas like-for-like; si la confianza es `incomparable`, la UI oculta deltas. Los **Gaps** pertenecen a una corrida individual y **no se incluyen** en la comparación (ni se llaman a `/api/gaps` en ese modo).

La franja **Salud del dato** muestra cobertura `done/planned`, frescura, si se usa parcial y si el periodo es comparable.

### Cómo leer los KPIs

- **Primarios (capa ejecutiva, alineada al digest AEO)**:
  - **Visibilidad de marca (General)** — % de observaciones (prompt × motor) donde la marca es visible (mención o cita). Por motor en badges (ChatGPT, Perplexity, Google AIO; Gemini pendiente).
  - **Cuota de voz (menciones)** — menciones de marca / (marca + competidores detectados). Distinto de citation SoV.
  - **AEO citation SoV** — share de citaciones/URLs de la marca (north star «contenido citable» / win-back VP).
  - **Gap vs rival** — diferencia de citation share frente al rival #1.
- **Diagnóstico**: Classic SERP SoV (orgánico), AIO availability, Brand citation in AIO, LLM mention/citation rates.
- El icono **ⓘ** abre un tooltip tipado (definición, fórmula, denominador, límites) compartido entre KpiBar, Compare y Salud del dato.
- El hint muestra `X/Y` y `prompt_set` / `data_health` (cobertura vs catálogo activo).
- En **Comparar**, los deltas son like-for-like. El badge `LFL · N compartidos · +/−` y el campo `confidence` (`comparable` / `weak` / `incomparable`) indican si la lectura es fiable.
- **Prompts con mayores cambios** — top ganancias/caídas de presencia por prompt vs la corrida ok anterior.

## Clusters

11 clusters de nivel superior + sin cluster:

- `software-engineering`, `otros`, `product-management`, `data-analytics`, `cloud-devops`
- `ai-roles`, `enterprise-platforms`, `ai-ml`, `marketing-growth`
- `brand`, `genericos`

La taxonomía canónica vive en `app/config/cluster_taxonomy.yaml`. Tras seed del roadmap H2, consolidar con:

```bash
python -m aeo.cluster_consolidate --apply
# o en un solo paso:
python -m aeo.roadmap_seed --apply --consolidate
```

CRUD en tab Prompts (gestor de clusters) o API `/api/meta/clusters`.

## Export JSON mensual (canal AEO / hub)

El informe ejecutivo mensual (`GET /api/reports/executive?grain=month`) incluye:

- `markdown` — contrato estable: sección «Contenido citable» usa **texto del prompt** (legacy importer); `prompt_id` vive en `params.json` / export
- `export` — JSON `aeo-export-v1` con indicadores, citas own/universe, competidores, URLs citadas y `prompt_base`

Descarga desde la tab Ejecutivo: mismo basename (`aeo-monthly-YYYY-MM.md` + `.json`).

**Versionado:** el campo `schema` vale `aeo-export-v1`. Renombrar o cambiar el tipo de una clave requiere `aeo-export-v2`. Documentación del contrato en el docstring de `aeo.export_monthly`.

Informe semanal por Slack/email (si `AEO_WEEKLY_REPORT_SEND=true`): lun 09:00 UTC `python -m aeo.weekly_report --send`.

## Presupuesto

| Variable | Default | Efecto |
|---|---|---|
| `MONTHLY_BUDGET_USD` | 100 | Bloquea `/api/runs/start` y live test |
| `DAILY_BUDGET_EUR` | 5 | Límite corridas SERP |
| `SERP_METHOD` | `standard` | `live` = más caro, más fresco |

## Más documentación

- [OPERATIONS.md](OPERATIONS.md) — troubleshooting, cron, batches
- [API.md](API.md) — referencia REST
- [ARCHITECTURE.md](ARCHITECTURE.md) — stack y datos
