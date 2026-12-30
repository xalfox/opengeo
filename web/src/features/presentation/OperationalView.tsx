import { useEffect, useMemo, useState } from "react";
import {
  api,
  type PresentationOperational,
  type PresentationRateBlock,
} from "../../shared/api/api";
import { theme } from "../../shared/theme";
import { especialidadLabel, engineLabel, sortEngines } from "./format";
import { HealthBanner } from "./HealthBanner";
import { DataTable } from "../../shared/ui/DataTable";

type Props = {
  week: string | null;
  prefix: string;
  limit?: number;
};

function cellStyle(p: number | null, low: boolean): React.CSSProperties {
  const alpha = typeof p === "number" ? 0.06 + p * 0.78 : 0;
  return {
    background: `rgba(3, 48, 40, ${alpha.toFixed(3)})`,
    color: low ? "#9aa5a1" : typeof p === "number" && p > 0.55 ? theme.white : theme.black,
    fontWeight: 600,
    textAlign: "center",
    whiteSpace: "nowrap",
  };
}

function ExternalLink({ url }: { url: string }) {
  return (
    <a
      href={url}
      target="_blank"
      rel="noreferrer"
      style={styles.link}
      title={url}
      onClick={(e) => e.stopPropagation()}
    >
      {url.length > 48 ? `${url.slice(0, 45)}…` : url}
    </a>
  );
}

/**
 * Punto 7: vista operativa — heatmap Especialidad×Motor (no marca) + gaps
 * accionables con URL propia candidata. La dimensión técnica "cluster" se
 * muestra SIEMPRE como "Especialidad".
 */
export function OperationalView({ week, prefix, limit = 50 }: Props) {
  const [data, setData] = useState<PresentationOperational | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    (async () => {
      try {
        setLoading(true);
        const d = await api.presentationOperational({
          week: week ?? undefined,
          prefix: prefix || undefined,
          limit,
        });
        if (!cancelled) {
          setData(d);
          setError(null);
        }
      } catch (e) {
        if (!cancelled) setError(e instanceof Error ? e.message : "Error cargando vista operativa");
      } finally {
        if (!cancelled) setLoading(false);
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [week, prefix, limit]);

  const { engines, rows } = useMemo(() => {
    const engineList = sortEngines(Array.from(new Set(data?.heatmap.map((c) => c.engine) ?? [])));
    const clusters = Array.from(new Set(data?.heatmap.map((c) => c.cluster) ?? [])).sort();
    const byKey = new Map<string, PresentationRateBlock>();
    for (const cell of data?.heatmap ?? []) byKey.set(`${cell.cluster}__${cell.engine}`, cell);
    const matrix = clusters.map((cluster) => ({
      cluster,
      cells: engineList.map((engine) => byKey.get(`${cluster}__${engine}`) ?? null),
    }));
    return { engines: engineList, rows: matrix };
  }, [data]);

  return (
    <>
      <HealthBanner health={data?.health ?? null} loading={loading} extra="Vista: operativa" />
      {error && <p style={styles.error}>{error}</p>}
      {loading && !data && <p style={styles.loading}>Cargando vista operativa…</p>}

      <section style={styles.wrap}>
        <div style={styles.head}>
          <h2 style={styles.title}>Heatmap Especialidad × Motor</h2>
          <p style={styles.subtitle}>
            Presencia no marca por especialidad y motor · gris = muestra baja (n&lt;10) · cada motor
            con su denominador.
          </p>
        </div>
        {data && rows.length ? (
          <div style={styles.scroll}>
            <DataTable>
<table className="data-table">
              <thead>
                <tr>
                  <th style={styles.thLeft}>Especialidad</th>
                  {engines.map((engine) => (
                    <th key={engine} style={styles.th}>
                      {engineLabel(engine)}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {rows.map(({ cluster, cells }) => (
                  <tr key={cluster || "none"}>
                    <td style={styles.tdLeft}>{especialidadLabel(cluster)}</td>
                    {cells.map((cell, i) => (
                      <td
                        key={`${cluster}-${engines[i]}`}
                        style={
                          cell
                            ? cellStyle(cell.p, cell.low_sample)
                            : { ...styles.tdEmpty, textAlign: "center" }
                        }
                        title={
                          cell
                            ? `${cell.k}/${cell.n} prompts · IC95% ${
                                cell.lo != null ? `${(cell.lo * 100).toFixed(1)}–` : ""
                              }${cell.hi != null ? `${(cell.hi * 100).toFixed(1)} %` : ""}${
                                cell.low_sample ? " · muestra baja (n<10)" : ""
                              }`
                            : "Sin datos"
                        }
                      >
                        {cell && cell.p != null ? `${(cell.p * 100).toFixed(0)} %` : "—"}
                      </td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
</DataTable>
          </div>
        ) : (
          !loading && <p style={styles.loading}>Sin datos de heatmap para esta selección.</p>
        )}
      </section>

      <section style={styles.wrap}>
        <div style={styles.head}>
          <h2 style={styles.title}>Oportunidades abiertas</h2>
          <p style={styles.subtitle}>
            Oportunidades abiertas ordenadas por impacto · URL propia candidata. No es el gap de
            presencia ni la cuota de citas.
          </p>
        </div>
        {data?.gaps.length ? (
          <div style={styles.scroll}>
            <DataTable>
<table className="data-table">
              <thead>
                <tr>
                  <th style={styles.thLeft}>Especialidad</th>
                  <th style={styles.thLeft}>Motor</th>
                  <th style={styles.thLeft}>Rival</th>
                  <th style={styles.thLeft}>URL citada (rival)</th>
                  <th style={styles.th}>Impacto</th>
                  <th style={styles.th}>Estado</th>
                  <th style={styles.thLeft}>URL propia candidata</th>
                </tr>
              </thead>
              <tbody>
                {data.gaps.map((g) => (
                  <tr key={g.opportunity_id}>
                    <td style={styles.tdLeft}>{especialidadLabel(g.cluster)}</td>
                    <td style={styles.tdLeft}>{engineLabel(g.engine)}</td>
                    <td style={styles.tdLeft}>{g.rival_domain ?? "—"}</td>
                    <td style={styles.tdLeft}>
                      {g.cited_url ? <ExternalLink url={g.cited_url} /> : "—"}
                    </td>
                    <td style={{ ...styles.td, textAlign: "center", fontWeight: 600 }}>
                      {typeof g.impact_score === "number" ? g.impact_score.toFixed(2) : "—"}
                    </td>
                    <td style={{ ...styles.td, textAlign: "center" }}>
                      <span style={styles.statusBadge}>{statusLabel(g.status)}</span>
                    </td>
                    <td style={styles.tdLeft}>
                      {g.candidate_own_url ? (
                        <ExternalLink url={g.candidate_own_url} />
                      ) : (
                        "—"
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
</DataTable>
          </div>
        ) : (
          !loading && <p style={styles.loading}>Sin gaps abiertos.</p>
        )}
      </section>
    </>
  );
}

function statusLabel(status: string): string {
  switch (status) {
    case "open":
      return "abierta";
    case "in_progress":
      return "en curso";
    case "done":
      return "resuelta";
    case "dismissed":
      return "descartada";
    default:
      return status;
  }
}

const styles: Record<string, React.CSSProperties> = {
  error: { margin: 0, color: theme.danger },
  loading: { margin: 0, opacity: 0.6, fontSize: 13 },
  wrap: {
    background: theme.white,
    border: `1px solid ${theme.gray300}`,
    borderRadius: theme.radius.md,
    padding: 16,
    display: "grid",
    gap: 12,
  },
  head: { display: "grid", gap: 2 },
  title: { margin: 0, fontSize: theme.type.section, color: theme.green400, fontWeight: 600 },
  subtitle: { margin: 0, fontSize: 12, opacity: 0.65 },
  scroll: { overflowX: "auto" },
  table: { width: "100%", borderCollapse: "collapse" as const, fontSize: 13 },
  thLeft: {
    textAlign: "left",
    padding: "6px 10px",
    borderBottom: `2px solid ${theme.gray300}`,
    fontSize: 12,
    color: theme.green400,
  },
  th: {
    textAlign: "center",
    padding: "6px 10px",
    borderBottom: `2px solid ${theme.gray300}`,
    fontSize: 12,
    color: theme.green400,
  },
  tdLeft: { textAlign: "left", padding: "6px 10px", borderBottom: `1px solid ${theme.gray300}` },
  td: { padding: "6px 10px", borderBottom: `1px solid ${theme.gray300}` },
  tdEmpty: { padding: "6px 10px", borderBottom: `1px solid ${theme.gray300}`, opacity: 0.4 },
  link: { color: theme.green400, textDecoration: "underline", wordBreak: "break-all" },
  statusBadge: {
    fontSize: 10,
    fontWeight: 600,
    background: theme.lime300,
    color: theme.green400,
    padding: "2px 8px",
    borderRadius: 999,
  },
};
