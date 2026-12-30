# MCP (Model Context Protocol)

Read-only MCP server for OpenGEO. Agents (Cursor, Claude Desktop, etc.) can query KPIs, visibility, gaps, runs, competitors, opportunities, citations, and reports without mutating data.

## Endpoint

| | |
|---|---|
| Transport | Streamable HTTP (JSON-RPC 2.0) |
| Path | `POST /mcp` |
| Prod URL | `https://<tu-dominio>/mcp` (vía `aeo-web`; la API no se expone directa) |

Auth (obligatoria cuando `AEO_API_KEY` está definida):

```
Authorization: Bearer <AEO_API_KEY>
# o
X-API-Key: <AEO_API_KEY>
```

Nginx **no** inyecta la key en `/mcp` (a diferencia de `/api/`). El cliente debe enviarla.

Gestionar la key: **Sistema → Operaciones → Seguridad** (generar / guardar / exportar). Solo admins.

## Cursor

```json
{
  "mcpServers": {
    "opengeo": {
      "url": "https://<tu-dominio>/mcp",
      "headers": {
        "Authorization": "Bearer <AEO_API_KEY>"
      }
    }
  }
}
```

Instrucciones y catálogo vivo también en **Sistema → API y MCP** del dashboard.

## Tools

Ver lista completa en `GET /api/meta/integration` → `mcp.tools`, o en la tab Sistema. Todas las tools son de solo lectura.

Principales:

- `get_health`, `get_kpis`, `compare_kpis_tool`, `what_changed`, `prompt_movers`
  - `get_kpis(week=…)`: el default MCP es `latest_run=true` y **ignora** `week` — pasar `latest_run=false` para forzar semana. Convención A: `week` = `run_id` semanal `YYYY-Www` (semana ISO cerrada).
- `get_visibility`, `list_clusters`, `get_sov`, `get_serp_sov`, `get_aio_overlap`
- `list_gaps`, `gap_prompts`
- `list_runs_tool`, `get_run_tool`, `run_coverage`, `runs_active`
- `list_prompts_tool`, `prompt_detail`, `list_candidates`
- `list_competitors`, `competitor_detail`, `competitor_kpis`, `competitor_series`, `competitor_playbook`
- `list_opportunities` — `latest_run` default **true**; `source_run_id?`, `status?`, `opportunity_type?`
- `opportunities_summary` — counts + freshness (`last_source_run_id`, `open_latest_run`, `open_older`, `cadence`)
- `list_opportunity_quick_wins` — top low-effort items from latest run (`week?`, `limit?`)
- Cadence: opportunities regenerate after each run `ok`/`partial`
- `list_citations`, `citations_summary_tool`, `owned_citations`
- `today_digest`, `weekly_report`, `executive_report`, `forecast`

Otras mutaciones (start run, research, admin secrets) → REST only.

## Smoke

```bash
curl -sf https://<tu-dominio>/health | jq .features
# debe incluir "mcp"

curl -sf -X POST https://<tu-dominio>/mcp \
  -H "Authorization: Bearer $AEO_API_KEY" \
  -H "Content-Type: application/json" \
  -H "Accept: application/json, text/event-stream" \
  -d '{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2024-11-05","capabilities":{},"clientInfo":{"name":"curl","version":"0"}}}'
```

## Implementation

- [`app/aeo/mcp_server.py`](../app/aeo/mcp_server.py) — FastMCP tools
- [`app/aeo/asgi_auth.py`](../app/aeo/asgi_auth.py) — pure ASGI auth (SSE-safe)
- [`app/aeo/integration_catalog.py`](../app/aeo/integration_catalog.py) — catalog for UI
- Dep: `mcp>=1.2.0,<2` (FastMCP). Uvicorn `--workers 1`.
