import { theme } from "../../shared/theme";
import type { Competitor } from "../../shared/api/api";

type Props = {
  tracked: Competitor[];
  discovered: Competitor[];
};

export function CompetitorsPanel({ tracked, discovered }: Props) {
  return (
    <section style={styles.grid}>
      <div style={styles.panel}>
        <h2 style={styles.heading}>Trackeados</h2>
        <ul style={styles.list}>
          {tracked.map((c) => (
            <li key={c.domain}>
              <strong>{c.name || c.domain}</strong>
              <span style={styles.meta}>{c.citations ?? 0} citas</span>
            </li>
          ))}
          {!tracked.length && <li>Sin competidores trackeados.</li>}
        </ul>
      </div>
      <div style={styles.panel}>
        <h2 style={styles.heading}>
          Nuevos descubiertos <span style={styles.chip}>{discovered.length}</span>
        </h2>
        <ul style={styles.list}>
          {discovered.slice(0, 15).map((c) => (
            <li key={c.domain}>
              <strong>{c.domain}</strong>
              <span style={styles.meta}>{c.citations ?? 0} citas</span>
            </li>
          ))}
          {!discovered.length && <li>Sin descubiertos nuevos.</li>}
        </ul>
      </div>
    </section>
  );
}

const styles: Record<string, React.CSSProperties> = {
  grid: { display: "grid", gridTemplateColumns: "1fr 1fr", gap: 16 },
  panel: {
    background: theme.white,
    border: `1px solid ${theme.gray300}`,
    borderRadius: 12,
    padding: 16,
  },
  heading: { marginTop: 0, color: theme.green400, display: "flex", alignItems: "center", gap: 8 },
  chip: {
    background: theme.lime300,
    color: theme.black,
    fontSize: 12,
    padding: "2px 8px",
    borderRadius: 999,
  },
  list: { listStyle: "none", padding: 0, margin: 0, display: "grid", gap: 8 },
  meta: { marginLeft: 8, color: "#667", fontSize: 12 },
};
