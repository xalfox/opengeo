import { useMemo, useState } from "react";
import type { Competitor } from "../../shared/api/api";
import { api } from "../../shared/api/api";
import { theme } from "../../shared/theme";
import { DataTable } from "../../shared/ui/DataTable";

type Props = {
  items: Competitor[];
  statusFilter: string;
  clusterFilter: string;
  onStatusFilter: (v: string) => void;
  onClusterFilter: (v: string) => void;
  clusters: string[];
  onSelect: (domain: string) => void;
  onChanged: () => void;
  hideFilters?: boolean;
  title?: string;
  readOnly?: boolean;
  loading?: boolean;
};

export function CompetitorMonitorTable({
  items,
  statusFilter,
  clusterFilter,
  onStatusFilter,
  onClusterFilter,
  clusters,
  onSelect,
  onChanged,
  hideFilters = false,
  title = "Monitorizar",
  readOnly = false,
  loading = false,
}: Props) {
  const [busyDomain, setBusyDomain] = useState<string | null>(null);
  const [renameDomain, setRenameDomain] = useState<string | null>(null);
  const [renameValue, setRenameValue] = useState("");
  const [error, setError] = useState<string | null>(null);

  const sorted = useMemo(
    () => [...items].sort((a, b) => (b.citations ?? 0) - (a.citations ?? 0)),
    [items],
  );

  async function updateStatus(domain: string, status: string, name?: string) {
    try {
      setBusyDomain(domain);
      setError(null);
      await api.updateCompetitor(domain, { status, name });
      onChanged();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Error actualizando");
    } finally {
      setBusyDomain(null);
    }
  }

  async function saveRename(domain: string, currentStatus: string) {
    await updateStatus(domain, currentStatus, renameValue || undefined);
    setRenameDomain(null);
  }

  return (
    <section style={styles.panel}>
      <div style={styles.header}>
        <h2 style={styles.heading}>
          {title}{" "}
          <span style={styles.count}>{loading ? "…" : items.length}</span>
        </h2>
        {!hideFilters && (
          <div style={styles.filters}>
            <label>
              Status{" "}
              <select value={statusFilter} onChange={(e) => onStatusFilter(e.target.value)}>
                <option value="">Todos</option>
                <option value="tracked">tracked</option>
                <option value="discovered">discovered</option>
                <option value="ignored">ignored</option>
              </select>
            </label>
            <label>
              Cluster{" "}
              <select value={clusterFilter} onChange={(e) => onClusterFilter(e.target.value)}>
                <option value="">Todos</option>
                {clusters.map((c) => (
                  <option key={c} value={c}>
                    {c}
                  </option>
                ))}
              </select>
            </label>
          </div>
        )}
      </div>
      {error && <p style={styles.error}>{error}</p>}
      <div style={styles.scroll}>
        <DataTable>
<table className="data-table">
          <thead>
            <tr>
              <th style={styles.th}>Dominio</th>
              <th style={styles.th}>Status</th>
              <th className="num" style={styles.th}>
                Citas{items[0]?.share_period ? ` (${items[0].share_period})` : ""}
              </th>
              <th className="num" style={styles.th}>
                Share{items[0]?.share_period ? ` (${items[0].share_period})` : ""}
              </th>
              <th style={styles.th}>Clusters</th>
              <th style={styles.th}>Visto</th>
              <th style={styles.th}>Acciones</th>
            </tr>
          </thead>
          <tbody>
            {loading && sorted.length === 0 ? (
              <tr>
                <td colSpan={7} style={styles.td}>
                  <span style={styles.skeleton}>Cargando competidores…</span>
                </td>
              </tr>
            ) : null}
            {sorted.map((c) => (
              <tr key={c.domain} style={styles.tr}>
                <td style={styles.td}>
                  <button type="button" style={styles.linkBtn} onClick={() => onSelect(c.domain)}>
                    <strong>{c.name || c.domain}</strong>
                    {c.name ? <div style={styles.sub}>{c.domain}</div> : null}
                  </button>
                </td>
                <td style={styles.td}>{c.status}</td>
                <td className="num" style={styles.td}>{c.citations ?? 0}</td>
                <td className="num" style={styles.td}>{((c.avg_share ?? 0) * 100).toFixed(1)}%</td>
                <td style={styles.td}>{ (c.clusters ?? []).join(", ") || "—" }</td>
                <td style={styles.td}>
                  <span style={styles.sub}>
                    {c.first_seen ?? "—"}
                    <br />
                    {c.last_seen ?? "—"}
                  </span>
                </td>
                <td style={styles.td}>
                  {readOnly ? (
                    <span style={styles.sub}>Solo lectura</span>
                  ) : (
                  <div style={styles.actions}>
                    {c.status !== "tracked" && (
                      <button
                        type="button"
                        style={styles.btnSm}
                        disabled={busyDomain === c.domain}
                        onClick={() => void updateStatus(c.domain, "tracked")}
                      >
                        Track
                      </button>
                    )}
                    {c.status !== "ignored" && (
                      <button
                        type="button"
                        style={styles.btnSm}
                        disabled={busyDomain === c.domain}
                        onClick={() => void updateStatus(c.domain, "ignored")}
                      >
                        Ignorar
                      </button>
                    )}
                    {renameDomain === c.domain ? (
                      <>
                        <input
                          style={styles.renameInput}
                          value={renameValue}
                          onChange={(e) => setRenameValue(e.target.value)}
                          placeholder="Nombre"
                        />
                        <button
                          type="button"
                          style={styles.btnSm}
                          onClick={() => void saveRename(c.domain, c.status)}
                        >
                          OK
                        </button>
                      </>
                    ) : (
                      <button
                        type="button"
                        style={styles.btnSm}
                        onClick={() => {
                          setRenameDomain(c.domain);
                          setRenameValue(c.name || "");
                        }}
                      >
                        Renombrar
                      </button>
                    )}
                  </div>
                  )}
                </td>
              </tr>
            ))}
            {!loading && !sorted.length && (
              <tr>
                <td colSpan={7} style={styles.td}>
                  Sin competidores para este filtro.
                </td>
              </tr>
            )}
          </tbody>
        </table>
</DataTable>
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
  },
  header: {
    display: "flex",
    justifyContent: "space-between",
    alignItems: "center",
    flexWrap: "wrap",
    gap: 12,
    marginBottom: 12,
  },
  heading: { margin: 0, color: theme.green400, fontSize: 16, display: "flex", alignItems: "center", gap: 8 },
  skeleton: {
    display: "inline-block",
    minWidth: 180,
    color: "#667",
    background: "linear-gradient(90deg, #e8eee9 25%, #f4f7f5 50%, #e8eee9 75%)",
    backgroundSize: "200% 100%",
    borderRadius: 6,
    padding: "6px 10px",
  },
  count: {
    background: theme.gray100,
    fontSize: 12,
    padding: "2px 8px",
    borderRadius: 999,
    fontWeight: 600,
  },
  filters: { display: "flex", gap: 12, fontSize: 13 },
  scroll: { overflowX: "auto" },
  table: { width: "100%", borderCollapse: "collapse", fontSize: 13 },
  th: {
    textAlign: "left",
    padding: "8px 6px",
    borderBottom: `1px solid ${theme.gray300}`,
    color: "#556",
    fontWeight: 600,
  },
  td: { padding: "8px 6px", borderBottom: `1px solid ${theme.gray100}`, verticalAlign: "top" },
  tr: {},
  linkBtn: {
    border: "none",
    background: "transparent",
    cursor: "pointer",
    textAlign: "left",
    fontFamily: theme.font,
    padding: 0,
    color: theme.black,
  },
  sub: { fontSize: 11, opacity: 0.65, marginTop: 2 },
  actions: { display: "flex", flexWrap: "wrap", gap: 4 },
  btnSm: {
    border: `1px solid ${theme.gray300}`,
    background: theme.white,
    borderRadius: 6,
    padding: "4px 8px",
    fontSize: 12,
    cursor: "pointer",
    fontFamily: theme.font,
  },
  renameInput: {
    width: 100,
    padding: "4px 6px",
    borderRadius: 6,
    border: `1px solid ${theme.gray300}`,
    fontFamily: theme.font,
    fontSize: 12,
  },
  error: { color: "#b00020", fontSize: 13 },
};
