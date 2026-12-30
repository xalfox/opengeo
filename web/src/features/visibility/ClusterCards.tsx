import { formatClusterLabel } from "../../shared/clusters";
import { theme } from "../../shared/theme";
import type { ClusterSummary } from "../../shared/api/api";

type Props = {
  clusters: ClusterSummary[];
};

function pct(n: number) {
  return `${(n * 100).toFixed(1)}%`;
}

export function ClusterCards({ clusters }: Props) {
  return (
    <section style={styles.grid}>
      {clusters.map((c) => {
        const rates = c.engines.map((e) => e.presence_rate ?? 0);
        const avg = rates.length ? rates.reduce((a, b) => a + b, 0) / rates.length : 0;
        return (
          <article key={c.id} style={styles.card}>
            <h3 style={styles.title}>{formatClusterLabel(c.id, c.label)}</h3>
            <p style={styles.rate}>{pct(avg)}</p>
            <p style={styles.classic}>
              SERP clásico: <strong>{pct(c.classic_sov ?? 0)}</strong>
            </p>
            <div style={styles.engines}>
              {c.engines.map((e) => (
                <span key={e.engine} style={styles.badge}>
                  {e.engine}: {pct(e.presence_rate ?? 0)}
                </span>
              ))}
            </div>
          </article>
        );
      })}
    </section>
  );
}

const styles: Record<string, React.CSSProperties> = {
  grid: {
    display: "grid",
    gridTemplateColumns: "repeat(auto-fill, minmax(220px, 1fr))",
    gap: 16,
  },
  card: {
    background: theme.white,
    border: `1px solid ${theme.gray300}`,
    borderRadius: 12,
    padding: 16,
  },
  title: {
    margin: 0,
    color: theme.green400,
    fontSize: 14,
    textTransform: "uppercase" as const,
    letterSpacing: "0.04em",
  },
  rate: {
    margin: "8px 0 4px",
    fontSize: 28,
    fontWeight: 700,
    color: theme.black,
  },
  classic: { margin: "0 0 8px", fontSize: 12, opacity: 0.75 },
  engines: { display: "flex", flexWrap: "wrap" as const, gap: 6 },
  badge: {
    fontSize: 11,
    background: theme.gray100,
    padding: "4px 8px",
    borderRadius: 999,
  },
};
