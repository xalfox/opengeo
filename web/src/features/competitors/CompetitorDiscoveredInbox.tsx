import { useCallback, useEffect, useState } from "react";
import type { Competitor } from "../../shared/api/api";
import { api } from "../../shared/api/api";
import { ErrorBanner } from "../../shared/ui/ErrorBanner";
import { theme } from "../../shared/theme";
import { DataTable } from "../../shared/ui/DataTable";

type Props = {
  onSelect: (domain: string) => void;
  onChanged: () => void;
  clusterOptions?: string[];
  readOnly?: boolean;
};

const PAGE_SIZE = 50;

export function CompetitorDiscoveredInbox({
  onSelect,
  onChanged,
  clusterOptions = [],
  readOnly = false,
}: Props) {
  const [items, setItems] = useState<Competitor[]>([]);
  const [total, setTotal] = useState(0);
  const [offset, setOffset] = useState(0);
  const [q, setQ] = useState("");
  const [qDebounced, setQDebounced] = useState("");
  const [cluster, setCluster] = useState("");
  const [busyDomain, setBusyDomain] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [bulkBusy, setBulkBusy] = useState(false);

  useEffect(() => {
    const t = window.setTimeout(() => setQDebounced(q.trim()), 250);
    return () => window.clearTimeout(t);
  }, [q]);

  const load = useCallback(async () => {
    try {
      setLoading(true);
      setError(null);
      const page = await api.discoveredCompetitors(PAGE_SIZE, {
        page: Math.floor(offset / PAGE_SIZE) + 1,
        q: qDebounced || undefined,
        cluster: cluster || undefined,
      });
      const itemsSafe = Array.isArray(page?.items) ? page.items : [];
      setItems(itemsSafe);
      setTotal(typeof page?.total === "number" ? page.total : itemsSafe.length);
      setSelected(new Set());
      if (!Array.isArray(page?.items)) {
        setError("Respuesta inesperada del servidor. Prueba a reintentar.");
      }
    } catch (e) {
      setError(e instanceof Error ? e.message : "Error cargando descubiertos");
      setItems([]);
      setTotal(0);
    } finally {
      setLoading(false);
    }
  }, [offset, qDebounced, cluster]);

  useEffect(() => {
    void load();
  }, [load]);

  useEffect(() => {
    setOffset(0);
  }, [qDebounced, cluster]);

  async function setStatus(domain: string, status: "tracked" | "ignored") {
    try {
      setBusyDomain(domain);
      setError(null);
      await api.updateCompetitor(domain, { status });
      onChanged();
      await load();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Error actualizando");
    } finally {
      setBusyDomain(null);
    }
  }

  async function bulkStatus(status: "tracked" | "ignored") {
    const domains = [...selected];
    if (!domains.length) return;
    try {
      setBulkBusy(true);
      setError(null);
      await api.bulkCompetitorStatus(domains, status);
      onChanged();
      await load();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Error en bulk");
    } finally {
      setBulkBusy(false);
    }
  }

  function toggle(domain: string) {
    setSelected((prev) => {
      const next = new Set(prev);
      if (next.has(domain)) next.delete(domain);
      else next.add(domain);
      return next;
    });
  }

  function toggleAll() {
    if (selected.size === items.length) setSelected(new Set());
    else setSelected(new Set(items.map((c) => c.domain)));
  }

  const page = Math.floor(offset / PAGE_SIZE) + 1;
  const pages = Math.max(1, Math.ceil(total / PAGE_SIZE));

  return (
    <section style={styles.panel}>
      <div style={styles.header}>
        <h2 style={styles.heading}>
          Descubiertos <span style={styles.chip}>{total}</span>
        </h2>
        <p style={styles.hint}>Citas acumuladas. Busca, pagina y bulk Trackear / Ignorar.</p>
      </div>
      <div style={styles.filters}>
        <input
          style={styles.input}
          placeholder="Buscar dominio, nombre o cluster…"
          value={q}
          onChange={(e) => setQ(e.target.value)}
        />
        <select style={styles.select} value={cluster} onChange={(e) => setCluster(e.target.value)}>
          <option value="">Todos los clusters</option>
          {clusterOptions.map((c) => (
            <option key={c} value={c}>
              {c}
            </option>
          ))}
        </select>
      </div>
      {selected.size > 0 && !readOnly && (
        <div style={styles.bulkBar}>
          <span style={styles.hint}>{selected.size} seleccionados</span>
          <button type="button" style={styles.btnTrack} disabled={bulkBusy} onClick={() => void bulkStatus("tracked")}>
            Trackear selección
          </button>
          <button type="button" style={styles.btnSm} disabled={bulkBusy} onClick={() => void bulkStatus("ignored")}>
            Ignorar selección
          </button>
        </div>
      )}
      {error && (
        <ErrorBanner
          message={error}
          onRetry={() => {
            void load();
          }}
        />
      )}
      {loading && <p style={styles.hint}>Cargando…</p>}
      <div style={styles.scroll}>
        <DataTable>
<table className="data-table">
          <thead>
            <tr>
              <th style={styles.th}>
                <input
                  type="checkbox"
                  checked={items.length > 0 && selected.size === items.length}
                  onChange={toggleAll}
                  aria-label="Seleccionar todos"
                />
              </th>
              <th style={styles.th}>Dominio</th>
              <th style={styles.th}>Citas (acum.)</th>
              <th style={styles.th}>Share</th>
              <th style={styles.th}>Clusters</th>
              <th style={styles.th}>Acciones</th>
            </tr>
          </thead>
          <tbody>
            {items.map((c) => (
              <tr key={c.domain}>
                <td style={styles.td}>
                  {!readOnly && (
                  <input
                    type="checkbox"
                    checked={selected.has(c.domain)}
                    onChange={() => toggle(c.domain)}
                    aria-label={`Seleccionar ${c.domain}`}
                  />
                  )}
                </td>
                <td style={styles.td}>
                  <button type="button" style={styles.linkBtn} onClick={() => onSelect(c.domain)}>
                    <strong>{c.name || c.domain}</strong>
                    {c.name ? <div style={styles.sub}>{c.domain}</div> : null}
                  </button>
                </td>
                <td style={styles.td}>{c.citations ?? 0}</td>
                <td style={styles.td}>{((c.avg_share ?? 0) * 100).toFixed(1)}%</td>
                <td style={styles.td}>{(c.clusters ?? []).join(", ") || "—"}</td>
                <td style={styles.td}>
                  {readOnly ? (
                    <span style={styles.sub}>—</span>
                  ) : (
                  <div style={styles.actions}>
                    <button
                      type="button"
                      style={styles.btnTrack}
                      disabled={busyDomain === c.domain}
                      onClick={() => void setStatus(c.domain, "tracked")}
                    >
                      Trackear
                    </button>
                    <button
                      type="button"
                      style={styles.btnSm}
                      disabled={busyDomain === c.domain}
                      onClick={() => void setStatus(c.domain, "ignored")}
                    >
                      Ignorar
                    </button>
                  </div>
                  )}
                </td>
              </tr>
            ))}
            {!loading && !items.length && (
              <tr>
                <td colSpan={6} style={styles.td}>
                  Sin resultados.
                </td>
              </tr>
            )}
          </tbody>
        </table>
</DataTable>
      </div>
      <div style={styles.pager}>
        <button
          type="button"
          style={styles.btnSm}
          disabled={offset <= 0}
          onClick={() => setOffset(Math.max(0, offset - PAGE_SIZE))}
        >
          Anterior
        </button>
        <span style={styles.hint}>
          Página {page} / {pages}
        </span>
        <button
          type="button"
          style={styles.btnSm}
          disabled={offset + PAGE_SIZE >= total}
          onClick={() => setOffset(offset + PAGE_SIZE)}
        >
          Siguiente
        </button>
      </div>
    </section>
  );
}

const styles: Record<string, React.CSSProperties> = {
  panel: {
    background: theme.white,
    border: `1px solid ${theme.gray300}`,
    borderRadius: 12,
    padding: 16,
    display: "grid",
    gap: 12,
  },
  header: { display: "grid", gap: 4 },
  heading: { margin: 0, fontSize: 16, color: theme.green400, display: "flex", gap: 8, alignItems: "center" },
  chip: {
    fontSize: 12,
    background: theme.lime300,
    color: theme.black,
    padding: "2px 8px",
    borderRadius: 999,
  },
  hint: { margin: 0, fontSize: 12, opacity: 0.7 },
  bulkBar: {
    display: "flex",
    gap: 8,
    flexWrap: "wrap",
    alignItems: "center",
    padding: "8px 10px",
    background: theme.gray100,
    borderRadius: 8,
  },
  filters: { display: "flex", gap: 8, flexWrap: "wrap" },
  input: {
    flex: 1,
    minWidth: 200,
    border: `1px solid ${theme.gray300}`,
    borderRadius: 10,
    padding: "8px 10px",
    fontFamily: theme.font,
  },
  select: {
    border: `1px solid ${theme.gray300}`,
    borderRadius: 10,
    padding: "8px 10px",
    fontFamily: theme.font,
  },
  error: { margin: 0, color: "#b00020", fontSize: 13 },
  scroll: { overflowX: "auto" },
  table: { width: "100%", borderCollapse: "collapse", fontSize: 13 },
  th: {
    textAlign: "left",
    padding: "8px 10px",
    borderBottom: `1px solid ${theme.gray300}`,
    fontSize: 11,
    textTransform: "uppercase",
    opacity: 0.7,
  },
  td: { padding: "8px 10px", borderBottom: `1px solid ${theme.gray300}`, verticalAlign: "top" },
  sub: { fontSize: 11, opacity: 0.65 },
  linkBtn: {
    border: "none",
    background: "transparent",
    padding: 0,
    textAlign: "left",
    cursor: "pointer",
    fontFamily: theme.font,
  },
  actions: { display: "flex", gap: 6, flexWrap: "wrap" },
  btnTrack: {
    border: "none",
    background: theme.green400,
    color: theme.white,
    borderRadius: 8,
    padding: "6px 10px",
    cursor: "pointer",
    fontSize: 12,
    fontFamily: theme.font,
  },
  btnSm: {
    border: `1px solid ${theme.gray300}`,
    background: theme.gray100,
    borderRadius: 8,
    padding: "6px 10px",
    cursor: "pointer",
    fontSize: 12,
    fontFamily: theme.font,
  },
  pager: { display: "flex", gap: 12, alignItems: "center" },
};
