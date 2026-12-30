import { useCallback, useEffect, useMemo, useState } from "react";
import { adminApi, api, type IntegrationCatalog } from "../../shared/api/api";
import { theme } from "../../shared/theme";
import { DataTable } from "../../shared/ui/DataTable";

export function ApiMcpDocsTab() {
  const [catalog, setCatalog] = useState<IntegrationCatalog | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [copied, setCopied] = useState<string | null>(null);

  const origin = typeof window !== "undefined" ? window.location.origin : "https://YOUR_HOST";

  const load = useCallback(async () => {
    try {
      setError(null);
      const data = await api.integrationCatalog();
      setCatalog(data);
    } catch (e) {
      setError(e instanceof Error ? e.message : "No se pudo cargar el catálogo");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  const cursorJson = useMemo(() => {
    const snippet = catalog?.snippets.cursor_mcp ?? {
      mcpServers: {
        "opengeo": {
          url: `${origin}/mcp`,
          headers: { Authorization: "Bearer <AEO_API_KEY>" },
        },
      },
    };
    // Prefer live origin so copy-paste works on this host
    const patched = structuredClone(snippet) as typeof snippet;
    if (patched.mcpServers?.["opengeo"]) {
      patched.mcpServers["opengeo"].url = `${origin}/mcp`;
    }
    return JSON.stringify(patched, null, 2);
  }, [catalog, origin]);

  const copy = async (key: string, text: string) => {
    try {
      await navigator.clipboard.writeText(text);
      setCopied(key);
      setTimeout(() => setCopied(null), 2000);
    } catch {
      setError("No se pudo copiar al portapapeles");
    }
  };

  if (loading) {
    return (
      <section style={styles.card}>
        <p style={styles.help}>Cargando catálogo API / MCP…</p>
      </section>
    );
  }

  return (
    <div style={styles.wrap}>
      {error && <p style={styles.error}>{error}</p>}

      <section style={styles.card}>
        <h2 style={styles.h2}>Integración externa</h2>
        <p style={styles.help}>
          REST y MCP para consumir OpenGEO desde scripts o agentes (Cursor, Claude). El dashboard usa{" "}
          <code>/api/</code> con API key inyectada por nginx; los clientes externos deben enviar{" "}
          <code>AEO_API_KEY</code>.
        </p>
        <ul style={styles.list}>
          <li>
            Base pública: <code>{origin}</code>
          </li>
          <li>
            REST: <code>{origin}/api/…</code>
          </li>
          <li>
            MCP: <code>{origin}/mcp</code> (Streamable HTTP, solo lectura)
          </li>
          <li>
            Health (sin key): <code>{origin}/health</code>
          </li>
        </ul>
      </section>

      <McpApiKeyCard origin={origin} />

      <section style={styles.card}>
        <h2 style={styles.h2}>Autenticación</h2>
        <p style={styles.help}>
          Valor = <code>AEO_API_KEY</code>. Revélala y expórtala en la tarjeta de arriba. Para
          rotarla, usa <strong>Operaciones → Seguridad y backup</strong>. No la pegues en chats ni
          commits.
        </p>
        <pre style={styles.pre}>{`Authorization: Bearer <AEO_API_KEY>
# o
X-API-Key: <AEO_API_KEY>`}</pre>
        <p style={styles.meta}>
          {catalog?.rest.note ??
            "/mcp no inyecta la key; el cliente debe autenticarse. Mutaciones (runs, research, admin) no están en MCP."}
        </p>
      </section>

      <section style={styles.card}>
        <div style={styles.rowBetween}>
          <h2 style={styles.h2}>Cursor — MCP</h2>
          <button type="button" style={styles.secondaryBtn} onClick={() => void copy("cursor", cursorJson)}>
            {copied === "cursor" ? "Copiado" : "Copiar JSON"}
          </button>
        </div>
        <p style={styles.help}>
          Plantilla con marcador. Para pegarla en Cursor (Settings → MCP) con la clave real, usa
          «Copiar JSON MCP» o «Descargar JSON» en la tarjeta de la clave.
        </p>
        <pre style={styles.pre}>{cursorJson}</pre>
      </section>

      <section style={styles.card}>
        <h2 style={styles.h2}>Ejemplos curl</h2>
        <Snippet
          title="Health"
          text={catalog?.snippets.curl_health?.replace("https://YOUR_HOST", origin) ?? `curl -sf ${origin}/health`}
          copied={copied}
          onCopy={copy}
          id="health"
        />
        <Snippet
          title="KPIs"
          text={
            catalog?.snippets.curl_kpis?.replace("https://YOUR_HOST", origin) ??
            `curl -sf -H 'Authorization: Bearer <AEO_API_KEY>' ${origin}/api/kpis?latest_run=true`
          }
          copied={copied}
          onCopy={copy}
          id="kpis"
        />
        <Snippet
          title="MCP initialize"
          text={
            catalog?.snippets.curl_mcp_initialize?.replace("https://YOUR_HOST/mcp", `${origin}/mcp`) ??
            `curl -sf -X POST ${origin}/mcp -H 'Authorization: Bearer <AEO_API_KEY>' …`
          }
          copied={copied}
          onCopy={copy}
          id="mcp"
        />
      </section>

      <section style={styles.card}>
        <h2 style={styles.h2}>Tools MCP ({catalog?.mcp.tools.length ?? 0})</h2>
        <p style={styles.help}>Solo lectura. Para mutaciones usa REST con rol operator/admin.</p>
        <div style={styles.tableWrap}>
          <DataTable>
<table className="data-table">
            <thead>
              <tr>
                <th style={styles.th}>Tool</th>
                <th style={styles.th}>Descripción</th>
                <th style={styles.th}>Args</th>
              </tr>
            </thead>
            <tbody>
              {(catalog?.mcp.tools ?? []).map((t) => (
                <tr key={t.name}>
                  <td style={styles.td}>
                    <code>{t.name}</code>
                  </td>
                  <td style={styles.td}>{t.description}</td>
                  <td style={styles.td}>
                    <code>{(t.args ?? []).join(", ") || "—"}</code>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
</DataTable>
        </div>
      </section>

      <section style={styles.card}>
        <h2 style={styles.h2}>REST lectura</h2>
        <EndpointTable rows={catalog?.rest.read ?? []} />
      </section>

      <section style={styles.card}>
        <h2 style={styles.h2}>REST escritura (no MCP)</h2>
        <EndpointTable rows={catalog?.rest.write ?? []} />
      </section>
    </div>
  );
}

type ApiKeyStatus = {
  configured: boolean;
  masked: string;
  source: string;
  length: number;
  env_still_active?: boolean;
};

function cursorMcpConfig(origin: string, apiKey: string) {
  return `${JSON.stringify(
    {
      mcpServers: {
        "opengeo": {
          url: `${origin}/mcp`,
          headers: { Authorization: `Bearer ${apiKey}` },
        },
      },
    },
    null,
    2,
  )}\n`;
}

function actionStyle(base: React.CSSProperties, enabled: boolean): React.CSSProperties {
  return enabled ? base : { ...base, opacity: 0.45, cursor: "not-allowed" };
}

function downloadText(filename: string, text: string, mime: string) {
  const blob = new Blob([text], { type: mime });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  a.click();
  URL.revokeObjectURL(url);
}

function McpApiKeyCard({ origin }: { origin: string }) {
  const [status, setStatus] = useState<ApiKeyStatus | null>(null);
  const [plain, setPlain] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [copied, setCopied] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    void adminApi
      .apiKeyStatus()
      .then((res) => {
        if (!cancelled) setStatus(res);
      })
      .catch((e: unknown) => {
        if (!cancelled) {
          setError(e instanceof Error ? e.message : "No se pudo leer el estado de la API key");
        }
      });
    return () => {
      cancelled = true;
    };
  }, []);

  const flashCopied = (key: string) => {
    setCopied(key);
    window.setTimeout(() => setCopied((current) => (current === key ? null : current)), 2000);
  };

  const reveal = async () => {
    setBusy(true);
    setError(null);
    try {
      const res = await adminApi.exportApiKey();
      setPlain(res.api_key);
      setStatus((prev) => ({
        configured: true,
        masked: res.masked,
        source: res.source,
        length: res.length,
        env_still_active: prev?.env_still_active,
      }));
    } catch (e) {
      setError(e instanceof Error ? e.message : "No se pudo exportar la API key");
    } finally {
      setBusy(false);
    }
  };

  const copyText = async (id: string, text: string) => {
    try {
      await navigator.clipboard.writeText(text);
      flashCopied(id);
    } catch {
      setError("No se pudo copiar al portapapeles");
    }
  };

  return (
    <section style={styles.card}>
      <h2 style={styles.h2}>Clave API para MCP</h2>
      <p style={styles.help}>
        <code>AEO_API_KEY</code> que Cursor y el resto de clientes MCP envían en{" "}
        <code>Authorization: Bearer …</code>. La clave en claro solo aparece al pulsar Ver clave.
      </p>
      {error && <p style={styles.error}>{error}</p>}
      <ul style={styles.list}>
        <li>Configurada: {status ? (status.configured ? "sí" : "no") : "…"}</li>
        <li>
          Valor: {status?.masked || "—"} · origen {status?.source ?? "—"}
          {status?.length ? ` · ${status.length} caracteres` : ""}
          {status?.env_still_active ? " · nginx aún usa una key antigua de env" : ""}
        </li>
      </ul>
      {!status?.configured && status ? (
        <p style={styles.help}>
          No hay clave. Genérala en <strong>Operaciones → Seguridad y backup</strong> y vuelve aquí
          para copiarla.
        </p>
      ) : null}
      <div style={styles.actions}>
        <button
          type="button"
          style={actionStyle(styles.primaryBtn, !busy && status?.configured !== false)}
          disabled={busy || status?.configured === false}
          onClick={() => void reveal()}
        >
          {busy ? "…" : plain ? "Actualizar clave" : "Ver clave"}
        </button>
        <button
          type="button"
          style={actionStyle(styles.secondaryBtn, Boolean(plain))}
          disabled={!plain}
          onClick={() => plain && void copyText("key", plain)}
        >
          {copied === "key" ? "Copiada" : "Copiar clave"}
        </button>
        <button
          type="button"
          style={actionStyle(styles.secondaryBtn, Boolean(plain))}
          disabled={!plain}
          onClick={() => plain && downloadText("aeo-api-key.txt", `${plain}\n`, "text/plain;charset=utf-8")}
        >
          Descargar .txt
        </button>
        <button
          type="button"
          style={actionStyle(styles.secondaryBtn, Boolean(plain))}
          disabled={!plain}
          onClick={() => plain && void copyText("mcp", cursorMcpConfig(origin, plain))}
        >
          {copied === "mcp" ? "JSON copiado" : "Copiar JSON MCP"}
        </button>
        <button
          type="button"
          style={actionStyle(styles.secondaryBtn, Boolean(plain))}
          disabled={!plain}
          onClick={() =>
            plain &&
            downloadText("aeo-mcp.json", cursorMcpConfig(origin, plain), "application/json;charset=utf-8")
          }
        >
          Descargar JSON
        </button>
        {plain ? (
          <button type="button" style={styles.secondaryBtn} onClick={() => setPlain(null)}>
            Ocultar
          </button>
        ) : null}
      </div>
      {plain ? (
        <pre style={styles.preKey}>{plain}</pre>
      ) : (
        <p style={styles.meta}>
          Copiar JSON MCP y Descargar JSON arman la config de Cursor con esta URL ({origin}/mcp) y
          la clave real.
        </p>
      )}
    </section>
  );
}

function Snippet({
  title,
  text,
  id,
  copied,
  onCopy,
}: {
  title: string;
  text: string;
  id: string;
  copied: string | null;
  onCopy: (key: string, text: string) => void;
}) {
  return (
    <div style={{ marginBottom: 12 }}>
      <div style={styles.rowBetween}>
        <strong style={{ fontSize: 13 }}>{title}</strong>
        <button type="button" style={styles.secondaryBtn} onClick={() => onCopy(id, text)}>
          {copied === id ? "Copiado" : "Copiar"}
        </button>
      </div>
      <pre style={styles.pre}>{text}</pre>
    </div>
  );
}

function EndpointTable({ rows }: { rows: { method: string; path: string; description: string }[] }) {
  return (
    <div style={styles.tableWrap}>
      <DataTable>
<table className="data-table">
        <thead>
          <tr>
            <th style={styles.th}>Método</th>
            <th style={styles.th}>Ruta</th>
            <th style={styles.th}>Descripción</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((r) => (
            <tr key={`${r.method}-${r.path}`}>
              <td style={styles.td}>
                <code>{r.method}</code>
              </td>
              <td style={styles.td}>
                <code>{r.path}</code>
              </td>
              <td style={styles.td}>{r.description}</td>
            </tr>
          ))}
        </tbody>
      </table>
</DataTable>
    </div>
  );
}

const styles: Record<string, React.CSSProperties> = {
  wrap: { display: "grid", gap: 20 },
  card: {
    background: theme.white,
    border: `1px solid ${theme.gray300}`,
    borderRadius: 12,
    padding: 16,
  },
  h2: { marginTop: 0, marginBottom: 8, color: theme.green400, fontSize: 18 },
  help: { color: "#556", fontSize: 13, margin: "4px 0 12px", lineHeight: 1.5 },
  meta: { fontSize: 12, color: "#445", marginTop: 8 },
  list: { margin: "0 0 8px", paddingLeft: 18, fontSize: 13, lineHeight: 1.7 },
  error: { color: "#b71c1c", margin: 0 },
  pre: {
    margin: "8px 0 0",
    padding: 12,
    background: theme.gray100,
    borderRadius: 8,
    fontSize: 12,
    overflowX: "auto",
    whiteSpace: "pre-wrap",
    wordBreak: "break-word",
  },
  rowBetween: {
    display: "flex",
    alignItems: "center",
    justifyContent: "space-between",
    gap: 12,
    flexWrap: "wrap",
  },
  actions: { display: "flex", flexWrap: "wrap", gap: 8, marginTop: 4 },
  primaryBtn: {
    background: theme.green400,
    color: theme.white,
    border: "none",
    borderRadius: 8,
    padding: "6px 12px",
    cursor: "pointer",
    fontWeight: 600,
    fontSize: 13,
  },
  preKey: {
    margin: "12px 0 0",
    padding: 12,
    background: theme.gray100,
    borderRadius: 8,
    fontSize: 13,
    overflowX: "auto",
    whiteSpace: "pre-wrap",
    wordBreak: "break-all",
  },
  secondaryBtn: {
    background: "transparent",
    border: `1px solid ${theme.green400}`,
    color: theme.green400,
    borderRadius: 8,
    padding: "6px 12px",
    cursor: "pointer",
    fontWeight: 600,
    fontSize: 13,
  },
  tableWrap: { overflowX: "auto" },
  table: { width: "100%", borderCollapse: "collapse", fontSize: 13 },
  th: {
    textAlign: "left",
    borderBottom: `1px solid ${theme.gray300}`,
    padding: "6px 8px",
    color: "#445",
  },
  td: {
    borderBottom: `1px solid ${theme.gray300}`,
    padding: "6px 8px",
    verticalAlign: "top",
  },
};
