import { Link } from "react-router-dom";
import { theme } from "../../shared/theme";
import type { Competitor } from "../../shared/api/api";

type Props = {
  tracked: Competitor[];
  discovered: Competitor[];
};

function topByCitations(items: Competitor[], n: number) {
  return [...items]
    .sort((a, b) => (b.citations ?? 0) - (a.citations ?? 0))
    .slice(0, n);
}

export function CompetitorsSummary({ tracked, discovered }: Props) {
  const topTracked = topByCitations(tracked, 5);
  const topDiscovered = topByCitations(discovered, 5);

  return (
    <section style={styles.wrap}>
      <div style={styles.header}>
        <h2 style={styles.heading}>Competidores</h2>
        <Link to="/competitors" style={styles.link}>
          Ver todos →
        </Link>
      </div>
      <div style={styles.grid}>
        <div style={styles.panel}>
          <h3 style={styles.sub}>Trackeados</h3>
          <ul style={styles.list}>
            {topTracked.map((c) => (
              <li key={c.domain}>
                <strong>{c.name || c.domain}</strong>
                <span style={styles.meta}>{c.citations ?? 0} citas</span>
              </li>
            ))}
            {!topTracked.length && <li style={styles.empty}>Sin trackeados.</li>}
          </ul>
        </div>
        <div style={styles.panel}>
          <h3 style={styles.sub}>
            Nuevos descubiertos{" "}
            {discovered.length > 0 && <span style={styles.chip}>{discovered.length}</span>}
          </h3>
          <ul style={styles.list}>
            {topDiscovered.map((c) => (
              <li key={c.domain}>
                <strong>{c.domain}</strong>
                <span style={styles.meta}>{c.citations ?? 0} citas</span>
              </li>
            ))}
            {!topDiscovered.length && <li style={styles.empty}>Sin descubiertos.</li>}
          </ul>
        </div>
      </div>
    </section>
  );
}

const styles: Record<string, React.CSSProperties> = {
  wrap: {
    background: theme.white,
    border: `1px solid ${theme.gray300}`,
    borderRadius: 12,
    padding: 16,
  },
  header: {
    display: "flex",
    justifyContent: "space-between",
    alignItems: "center",
    marginBottom: 12,
  },
  heading: { margin: 0, color: theme.green400, fontSize: 16 },
  link: {
    color: theme.green400,
    fontWeight: 600,
    fontSize: 14,
    textDecoration: "none",
  },
  grid: { display: "grid", gridTemplateColumns: "1fr 1fr", gap: 16 },
  panel: {},
  sub: {
    margin: "0 0 8px",
    fontSize: 14,
    color: theme.black,
    display: "flex",
    alignItems: "center",
    gap: 8,
  },
  chip: {
    background: theme.lime300,
    color: theme.black,
    fontSize: 12,
    padding: "2px 8px",
    borderRadius: 999,
  },
  list: { listStyle: "none", padding: 0, margin: 0, display: "grid", gap: 6 },
  meta: { marginLeft: 8, color: "#667", fontSize: 12 },
  empty: { color: "#667", fontSize: 13 },
};
