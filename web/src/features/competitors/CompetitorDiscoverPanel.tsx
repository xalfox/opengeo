import { useEffect, useState } from "react";
import {
  api,
  type ClusterCatalog,
  type DiscoverCandidate,
} from "../../shared/api/api";
import { theme } from "../../shared/theme";
import { DataTable } from "../../shared/ui/DataTable";

type Props = {
  clusters: ClusterCatalog[];
  onConfirmed: () => void;
};

export function CompetitorDiscoverPanel({ clusters, onConfirmed }: Props) {
  const [cluster, setCluster] = useState("");
  const [seed, setSeed] = useState("");
  const [includeExternal, setIncludeExternal] = useState(false);
  const [estimate, setEstimate] = useState<number | null>(null);
  const [candidates, setCandidates] = useState<DiscoverCandidate[]>([]);
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [busy, setBusy] = useState<string | null>(null);
  const [message, setMessage] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [cost, setCost] = useState<number | null>(null);

  useEffect(() => {
    if (!includeExternal) {
      setEstimate(0);
      return;
    }
    void api
      .discoverCompetitorsEstimate({ include_external: true, cluster: cluster || undefined })
      .then((r) => setEstimate(r.estimated_cost_usd))
      .catch(() => setEstimate(null));
  }, [includeExternal, cluster]);

  async function runDiscover() {
    if (!cluster && !seed.trim()) {
      setError("Selecciona un cluster o introduce un seed keyword");
      return;
    }
    try {
      setBusy("discover");
      setError(null);
      setMessage(null);
      const res = await api.discoverCompetitors({
        cluster: cluster || undefined,
        seed_keyword: seed.trim() || undefined,
        include_external: includeExternal,
        limit: 30,
      });
      setCandidates(res.candidates);
      setSelected(new Set(res.candidates.slice(0, 10).map((c) => c.domain)));
      setCost(res.cost_usd);
      setMessage(`${res.candidates.length} candidatos encontrados`);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Error en investigación");
    } finally {
      setBusy(null);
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

  async function confirm(status: "tracked" | "discovered") {
    if (!selected.size) return;
    try {
      setBusy(status);
      setError(null);
      const res = await api.confirmDiscoveredCompetitors({
        domains: Array.from(selected),
        status,
        cluster: cluster || undefined,
      });
      setMessage(`${res.count} dominios guardados como ${status}`);
      onConfirmed();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Error al confirmar");
    } finally {
      setBusy(null);
    }
  }

  return (
    <section style={styles.panel}>
      <h2 style={styles.heading}>Investigar competidores</h2>
      <div style={styles.controls}>
        <label style={styles.label}>
          Cluster
          <select
            style={styles.input}
            value={cluster}
            onChange={(e) => setCluster(e.target.value)}
          >
            <option value="">—</option>
            {clusters
              .filter((c) => c.id && !c.virtual)
              .map((c) => (
                <option key={c.id} value={c.id}>
                  {c.label || c.id}
                </option>
              ))}
          </select>
        </label>
        <label style={styles.label}>
          Seed keyword (opcional)
          <input
            style={styles.input}
            value={seed}
            onChange={(e) => setSeed(e.target.value)}
            placeholder="ej. freelance react"
          />
        </label>
        <label style={styles.check}>
          <input
            type="checkbox"
            checked={includeExternal}
            onChange={(e) => setIncludeExternal(e.target.checked)}
          />
          Incluir búsqueda externa (DataForSEO)
          {includeExternal && estimate != null && (
            <span style={styles.cost}> ~${estimate.toFixed(3)}</span>
          )}
        </label>
        <button
          type="button"
          style={styles.btnPrimary}
          onClick={() => void runDiscover()}
          disabled={!!busy}
        >
          {busy === "discover" ? "Investigando…" : "Investigar"}
        </button>
      </div>

      {cost != null && cost > 0 && (
        <p style={styles.meta}>Coste externo: ${cost.toFixed(4)}</p>
      )}
      {message && <p style={styles.ok}>{message}</p>}
      {error && <p style={styles.error}>{error}</p>}

      {!!candidates.length && (
        <>
          <DataTable>
<table className="data-table">
            <thead>
              <tr>
                <th style={styles.th}></th>
                <th style={styles.th}>Dominio</th>
                <th style={styles.th}>Citas</th>
                <th style={styles.th}>Clusters</th>
                <th style={styles.th}>Fuentes</th>
              </tr>
            </thead>
            <tbody>
              {candidates.map((c) => (
                <tr key={c.domain}>
                  <td style={styles.td}>
                    <input
                      type="checkbox"
                      checked={selected.has(c.domain)}
                      onChange={() => toggle(c.domain)}
                    />
                  </td>
                  <td style={styles.td}>
                    <strong>{c.domain}</strong>
                  </td>
                  <td style={styles.td}>{c.citations}</td>
                  <td style={{ ...styles.td, ...styles.small }}>{c.clusters.join(", ") || "—"}</td>
                  <td style={{ ...styles.td, ...styles.small }}>{c.sources.join(", ")}</td>
                </tr>
              ))}
            </tbody>
          </table>
</DataTable>
          <div style={styles.actions}>
            <button
              type="button"
              style={styles.btnPrimary}
              disabled={!selected.size || !!busy}
              onClick={() => void confirm("tracked")}
            >
              Trackear seleccionados ({selected.size})
            </button>
            <button
              type="button"
              style={styles.btn}
              disabled={!selected.size || !!busy}
              onClick={() => void confirm("discovered")}
            >
              Añadir como descubiertos
            </button>
          </div>
        </>
      )}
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
  heading: { margin: "0 0 12px", color: theme.green400, fontSize: 16 },
  controls: { display: "flex", flexWrap: "wrap", gap: 12, alignItems: "flex-end" },
  label: { display: "grid", gap: 4, fontSize: 13, flex: "1 1 160px" },
  input: {
    padding: "8px 10px",
    borderRadius: 8,
    border: `1px solid ${theme.gray300}`,
    fontFamily: theme.font,
  },
  check: { display: "flex", alignItems: "center", gap: 8, fontSize: 13, flex: "1 1 220px" },
  cost: { color: "#667", fontSize: 12 },
  btnPrimary: {
    border: "none",
    background: theme.lime300,
    color: theme.black,
    borderRadius: 8,
    padding: "10px 16px",
    cursor: "pointer",
    fontWeight: 600,
    fontFamily: theme.font,
  },
  btn: {
    border: `1px solid ${theme.gray300}`,
    background: theme.white,
    borderRadius: 8,
    padding: "10px 16px",
    cursor: "pointer",
    fontFamily: theme.font,
  },
  table: { width: "100%", borderCollapse: "collapse", marginTop: 12, fontSize: 13 },
  th: {
    textAlign: "left",
    padding: "8px 6px",
    borderBottom: `1px solid ${theme.gray300}`,
    color: "#556",
  },
  td: { padding: "8px 6px", borderBottom: `1px solid ${theme.gray100}` },
  small: { fontSize: 12, opacity: 0.8 },
  actions: { display: "flex", gap: 8, marginTop: 12, flexWrap: "wrap" },
  meta: { margin: "8px 0 0", fontSize: 12, opacity: 0.75 },
  ok: { margin: "8px 0 0", color: theme.green400, fontSize: 13 },
  error: { margin: "8px 0 0", color: "#b00020", fontSize: 13 },
};
