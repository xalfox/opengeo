import { theme } from "../theme";

export type WarningSeverity = "info" | "warning" | "critical";

export type StructuredWarning = {
  id: string;
  severity: WarningSeverity;
  title: string;
  explanation: string;
  impact: string;
  action: string;
};

type Props = {
  warnings: StructuredWarning[];
};

const SEVERITY_STYLE: Record<WarningSeverity, React.CSSProperties> = {
  info: { background: "#e8f4fd", borderColor: "#90caf9", color: "#0d47a1" },
  warning: { background: "#fff3cd", borderColor: "#ffcc80", color: "#856404" },
  critical: { background: "#fdecea", borderColor: "#f5c2c0", color: "#b00020" },
};

export function WarningBanner({ warnings }: Props) {
  if (!warnings.length) return null;
  return (
    <div style={styles.list}>
      {warnings.map((w) => (
        <article
          key={w.id}
          role="status"
          style={{ ...styles.card, ...SEVERITY_STYLE[w.severity] }}
        >
          <div style={styles.head}>
            <span style={styles.sev}>{w.severity.toUpperCase()}</span>
            <strong>{w.title}</strong>
          </div>
          <p style={styles.p}>{w.explanation}</p>
          <p style={styles.p}>
            <em>Impacto:</em> {w.impact}
          </p>
          <p style={styles.p}>
            <em>Acción:</em> {w.action}
          </p>
        </article>
      ))}
    </div>
  );
}

const styles: Record<string, React.CSSProperties> = {
  list: { display: "grid", gap: 10 },
  card: {
    border: "1px solid",
    borderRadius: 10,
    padding: "10px 12px",
    fontSize: 13,
    lineHeight: 1.4,
    fontFamily: theme.font,
  },
  head: { display: "flex", gap: 8, alignItems: "center", marginBottom: 4 },
  sev: {
    fontSize: 10,
    fontWeight: 800,
    letterSpacing: "0.04em",
    padding: "2px 6px",
    borderRadius: 4,
    background: "rgba(0,0,0,0.08)",
  },
  p: { margin: "4px 0 0" },
};
