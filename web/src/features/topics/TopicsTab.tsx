import { useEffect, useMemo, useState } from "react";
import { api } from "../../shared/api/api";
import { ErrorBanner } from "../../shared/ui/ErrorBanner";
import { TableSkeleton } from "../../shared/ui/TableSkeleton";
import { theme } from "../../shared/theme";

type TopicRow = {
  id: string;
  label: string;
  prompt_count?: number;
  // SoV / presence / gap fields (populated if available from backend)
  presence_rate?: number;
  citation_share?: number;
  gap_pp?: number;
  sentiment?: string;
  sentiment_n?: number;
  sentiment_counts?: Record<string, number>;
};

function fmtNum(n: number | undefined | null) {
  if (n == null) return "—";
  return n.toLocaleString("es-ES");
}

function sentimentLabel(row: TopicRow) {
  if (!row.sentiment || !row.sentiment_n) return "—";
  const map: Record<string, string> = {
    positive: "Positivo",
    mixed: "Mixto",
    negative: "Negativo",
    neutral: "Neutral",
  };
  return `${map[row.sentiment] || row.sentiment} (${fmtNum(row.sentiment_n)})`;
}

export function TopicsTab() {
  const [topics, setTopics] = useState<TopicRow[]>([]);
  const [period, setPeriod] = useState<string | null>(null);
  const [partial, setPartial] = useState(false);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const load = () => {
    setLoading(true);
    setError(null);
    void api
      .topics()
      .then((res) => {
        setTopics((res.topics as TopicRow[]) || []);
        setPeriod(res.period ?? null);
        setPartial(Boolean(res.partial));
      })
      .catch((e: unknown) => setError(e instanceof Error ? e.message : "Error cargando topics"))
      .finally(() => setLoading(false));
  };

  useEffect(() => {
    load();
  }, []);

  const sorted = useMemo(
    () => [...topics].sort((a, b) => (b.prompt_count ?? 0) - (a.prompt_count ?? 0)),
    [topics],
  );

  const hasPresence = sorted.some((t) => t.presence_rate != null);
  const hasCitation = sorted.some((t) => t.citation_share != null);
  const hasGap = sorted.some((t) => t.gap_pp != null);
  const hasSentiment = sorted.some((t) => t.sentiment != null && (t.sentiment_n ?? 0) > 0);

  return (
    <div style={styles.page}>
      {error && <ErrorBanner message={error} onRetry={load} />}

      <section style={styles.card}>
        <h2 style={styles.h2}>Topics / Clusters ({fmtNum(topics.length)})</h2>
        <p style={styles.help}>
          Periodo: {period ?? "—"}
          {partial ? " (parcial)" : ""}. SoV, presencia y gap por cluster temático.
        </p>
        {loading && !topics.length ? (
          <TableSkeleton rows={8} cols={6} label="Cargando topics" />
        ) : (
          <div style={styles.tableWrap}>
            <table className="data-table" style={styles.table}>
              <thead>
                <tr>
                  <th style={styles.th}>Cluster</th>
                  <th style={styles.th}>Etiqueta</th>
                  <th className="num" style={styles.th}>Prompts</th>
                  {hasSentiment && <th style={styles.th}>Sentimiento</th>}
                  {hasPresence && (
                    <th className="num" style={styles.th}>Presencia %</th>
                  )}
                  {hasCitation && (
                    <th className="num" style={styles.th}>SoV citas</th>
                  )}
                  {hasGap && (
                    <th className="num" style={styles.th}>Gap pp</th>
                  )}
                </tr>
              </thead>
              <tbody>
                {sorted.map((topic) => {
                  return (
                    <tr key={topic.id}>
                      <td style={styles.td}>
                        <code style={styles.id}>{topic.id}</code>
                      </td>
                      <td style={{ ...styles.td, fontWeight: 600 }}>{topic.label || topic.id}</td>
                      <td className="num" style={styles.td}>{fmtNum(topic.prompt_count)}</td>
                      {hasSentiment && (
                        <td style={styles.td}>{sentimentLabel(topic)}</td>
                      )}
                      {hasPresence && (
                        <td className="num" style={styles.td}>
                          {topic.presence_rate != null
                            ? `${(topic.presence_rate * 100).toFixed(1)}%`
                            : "—"}
                        </td>
                      )}
                      {hasCitation && (
                        <td className="num" style={styles.td}>
                          {topic.citation_share != null
                            ? `${(topic.citation_share * 100).toFixed(1)}%`
                            : "—"}
                        </td>
                      )}
                      {hasGap && (
                        <td className="num" style={{ ...styles.td, color: (topic.gap_pp ?? 0) < 0 ? "#b00020" : theme.green400 }}>
                          {topic.gap_pp != null ? `${topic.gap_pp > 0 ? "+" : ""}${topic.gap_pp.toFixed(1)}` : "—"}
                        </td>
                      )}
                    </tr>
                  );
                })}
                {!sorted.length && !loading && (
                  <tr>
                    <td colSpan={9} style={{ ...styles.td, opacity: 0.6 }}>
                      Sin topics disponibles
                    </td>
                  </tr>
                )}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </div>
  );
}

const styles: Record<string, React.CSSProperties> = {
  page: { display: "grid", gap: 16 },
  card: {
    background: theme.white,
    border: `1px solid ${theme.gray300}`,
    borderRadius: 12,
    padding: 16,
  },
  h2: { marginTop: 0, color: theme.green400, fontSize: 18 },
  help: { margin: "0 0 12px", fontSize: 13, color: "#556" },
  empty: { margin: 0, opacity: 0.6, fontSize: 13 },
  tableWrap: { overflowX: "auto" },
  table: { width: "100%", borderCollapse: "collapse", fontSize: 13 },
  th: {
    textAlign: "left",
    padding: "8px 6px",
    borderBottom: `1px solid ${theme.gray300}`,
    color: theme.green400,
    fontSize: 12,
  },
  td: {
    padding: "8px 6px",
    borderBottom: `1px solid ${theme.gray300}`,
    verticalAlign: "top",
  },
  id: {
    fontSize: 11,
    background: theme.gray100,
    borderRadius: 4,
    padding: "1px 5px",
  },
};
