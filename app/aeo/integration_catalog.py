"""Machine-readable integration catalog for REST + MCP (Sistema UI + docs)."""

from __future__ import annotations

from typing import Any

from aeo.mcp_server import MCP_TOOL_CATALOG

REST_READ: list[dict[str, str]] = [
    {"method": "GET", "path": "/health", "description": "Health + feature flags (sin API key)"},
    {"method": "GET", "path": "/api/kpis", "description": "KPIs globales (?latest_run, week, run_id)"},
    {"method": "GET", "path": "/api/kpis/compare", "description": "Comparar dos runs"},
    {"method": "GET", "path": "/api/kpis/what-changed", "description": "Última vs anterior SERP"},
    {"method": "GET", "path": "/api/kpis/prompt-movers", "description": "Top movers de presencia"},
    {"method": "GET", "path": "/api/visibility", "description": "Matriz por prompt"},
    {"method": "GET", "path": "/api/clusters", "description": "Resumen clusters + SoV"},
    {"method": "GET", "path": "/api/sov", "description": "Serie AEO presence/citation"},
    {"method": "GET", "path": "/api/serp-sov", "description": "Classic SERP SoV"},
    {"method": "GET", "path": "/api/serp-sov/overlap", "description": "AIO vs orgánico"},
    {"method": "GET", "path": "/api/gaps", "description": "Gaps de visibilidad"},
    {"method": "GET", "path": "/api/gaps/prompts", "description": "Drilldown prompts sin señal"},
    {"method": "GET", "path": "/api/runs", "description": "Historial de corridas"},
    {"method": "GET", "path": "/api/runs/active", "description": "Corrida en curso"},
    {"method": "GET", "path": "/api/runs/{run_id}", "description": "Detalle de corrida"},
    {"method": "GET", "path": "/api/runs/{run_id}/coverage", "description": "Cobertura planned vs ingested"},
    {"method": "GET", "path": "/api/prompts", "description": "Catálogo de prompts"},
    {"method": "GET", "path": "/api/prompts/{id}/detail", "description": "Detalle de un prompt"},
    {"method": "GET", "path": "/api/prompts/candidates", "description": "Candidatos"},
    {"method": "GET", "path": "/api/competitors", "description": "Competidores"},
    {"method": "GET", "path": "/api/competitors/{domain}", "description": "Detalle competidor"},
    {"method": "GET", "path": "/api/competitors/kpis", "description": "KPIs competidores"},
    {"method": "GET", "path": "/api/competitors/series", "description": "Series multi-dominio"},
    {"method": "GET", "path": "/api/competitors/playbook", "description": "Playbook rival"},
    {"method": "GET", "path": "/api/opportunities", "description": "Cola de oportunidades (latest_run, source_run_id)"},
    {"method": "GET", "path": "/api/opportunities/summary", "description": "Resumen + frescura oportunidades"},
    {"method": "GET", "path": "/api/opportunities/quick-wins", "description": "Quick wins semanales"},
    {"method": "GET", "path": "/api/citations", "description": "Filas de citas"},
    {"method": "GET", "path": "/api/citations/summary", "description": "Agregados de citas"},
    {"method": "GET", "path": "/api/attribution/owned", "description": "Citas owned"},
    {"method": "GET", "path": "/api/today", "description": "Digest diario"},
    {"method": "GET", "path": "/api/reports/weekly", "description": "Informe semanal"},
    {"method": "GET", "path": "/api/reports/executive", "description": "Informe ejecutivo"},
    {"method": "GET", "path": "/api/reports/forecast", "description": "Forecast SoV"},
    {"method": "GET", "path": "/api/meta/integration", "description": "Este catálogo"},
]

REST_WRITE: list[dict[str, str]] = [
    {"method": "POST", "path": "/api/runs/start", "description": "Lanzar corrida (coste)"},
    {"method": "POST", "path": "/api/runs/estimate", "description": "Estimar coste (sin ejecutar)"},
    {"method": "POST", "path": "/api/research/discover", "description": "Research discover"},
    {"method": "POST", "path": "/api/research/generate", "description": "Generar candidatos"},
    {"method": "POST", "path": "/api/live/test", "description": "Live test de un prompt"},
    {"method": "POST", "path": "/api/prompts", "description": "Crear prompt"},
    {"method": "PATCH", "path": "/api/prompts/{id}", "description": "Editar prompt"},
    {"method": "POST", "path": "/api/opportunities", "description": "Crear oportunidad"},
    {"method": "POST", "path": "/api/opportunities/generate", "description": "Generar oportunidades desde run"},
    {"method": "POST", "path": "/api/opportunities/bulk-status", "description": "Bulk status oportunidades"},
    {"method": "PATCH", "path": "/api/opportunities/{id}", "description": "Actualizar oportunidad"},
    {"method": "PATCH", "path": "/api/admin/config", "description": "Config sistema (admin key)"},
]


def build_integration_catalog(*, public_base_url: str = "") -> dict[str, Any]:
    base = (public_base_url or "").rstrip("/")
    mcp_url = f"{base}/mcp" if base else "/mcp"
    api_base = f"{base}/api" if base else "/api"
    return {
        "api_version": "1.0.0",
        "mcp": {
            "transport": "streamable-http",
            "path": "/mcp",
            "url": mcp_url,
            "read_only": True,
            "auth": [
                "Authorization: Bearer <AEO_API_KEY>",
                "X-API-Key: <AEO_API_KEY>",
            ],
            "tools": MCP_TOOL_CATALOG,
        },
        "rest": {
            "base_path": "/api",
            "url": api_base,
            "auth": [
                "X-API-Key: <AEO_API_KEY>",
                "Authorization: Bearer <AEO_API_KEY>",
            ],
            "note": (
                "El dashboard inyecta la API key en /api/ vía nginx. "
                "Clientes externos (MCP, curl) deben enviar la key. "
                "/mcp no inyecta key."
            ),
            "read": REST_READ,
            "write": REST_WRITE,
        },
        "snippets": {
            "cursor_mcp": {
                "mcpServers": {
                    "opengeo": {
                        "url": mcp_url if base else "https://YOUR_HOST/mcp",
                        "headers": {"Authorization": "Bearer <AEO_API_KEY>"},
                    }
                }
            },
            "curl_health": "curl -sf {base}/health".format(base=base or "https://YOUR_HOST"),
            "curl_kpis": (
                "curl -sf -H 'Authorization: Bearer <AEO_API_KEY>' "
                "{base}/api/kpis?latest_run=true"
            ).format(base=base or "https://YOUR_HOST"),
            "curl_mcp_initialize": (
                "curl -sf -X POST {mcp} "
                "-H 'Authorization: Bearer <AEO_API_KEY>' "
                "-H 'Content-Type: application/json' "
                "-H 'Accept: application/json, text/event-stream' "
                "-d '{{\"jsonrpc\":\"2.0\",\"id\":1,\"method\":\"initialize\","
                "\"params\":{{\"protocolVersion\":\"2024-11-05\","
                "\"capabilities\":{{}},\"clientInfo\":{{\"name\":\"curl\",\"version\":\"0\"}}}}}}'"
            ).format(mcp=mcp_url if base else "https://YOUR_HOST/mcp"),
        },
    }
