import type { DataHealth } from "../api/api";
import { theme } from "../theme";
import { InfoTip } from "./InfoTip";

type Props = {
  health: DataHealth | null | undefined;
  loading?: boolean;
};

function covLabel(c: { done: number; planned: number; rate: number } | undefined) {
  if (!c) return "—";
  const pct = (c.rate * 100).toFixed(1);
  return `${c.done}/${c.planned} · ${pct}%`;
}

export function DataHealthStrip({ health, loading }: Props) {
  if (loading && !health) {
    return (
      <div style={styles.wrap}>
        <span style={styles.muted}>Cargando salud del dato…</span>
      </div>
    );
  }
  if (!health) return null;

  const serp = health.serp_coverage;
  const llm = health.llm_coverage;

  return (
    <div style={styles.wrap}>
      <span style={styles.title}>Salud del dato</span>
      {health.using_partial && <span style={styles.badgeDanger}>Corrida parcial</span>}
      {!health.using_partial && health.serp_status === "ok" && (
        <span style={styles.badgeOk}>Última completa</span>
      )}
      <span style={styles.chip}>
        SERP {covLabel(serp)}
        <InfoTip metricId="serp_coverage" />
      </span>
      <span style={styles.chip}>
        LLM {covLabel(llm)}
        <InfoTip metricId="llm_coverage" />
      </span>
      <span style={styles.chip}>
        Catálogo {health.active_catalog}
        <InfoTip metricId="active_catalog" />
      </span>
      {health.freshness_hours != null && (
        <span style={styles.chip}>Frescura {health.freshness_hours.toFixed(1)} h</span>
      )}
      <span style={health.comparable_to_previous ? styles.chip : styles.chipWarn}>
        {health.comparable_to_previous ? "Comparable vs anterior" : "No comparable vs anterior"}
        <InfoTip metricId="comparable_to_previous" />
      </span>
      {health.serp_run_id && (
        <span style={styles.muted}>
          {health.serp_run_id}
          {health.llm_run_id && health.llm_run_id !== health.serp_run_id
            ? ` · LLM ${health.llm_run_id}`
            : ""}
        </span>
      )}
    </div>
  );
}

const styles: Record<string, React.CSSProperties> = {
  wrap: {
    display: "flex",
    flexWrap: "wrap",
    gap: 8,
    alignItems: "center",
    background: theme.white,
    border: `1px solid ${theme.gray300}`,
    borderRadius: 12,
    padding: "10px 12px",
  },
  title: { fontSize: 12, fontWeight: 700, color: theme.green400, marginRight: 4 },
  chip: {
    fontSize: 11,
    background: theme.gray100,
    padding: "4px 8px",
    borderRadius: 6,
  },
  chipWarn: {
    fontSize: 11,
    background: "#fff3cd",
    color: "#856404",
    padding: "4px 8px",
    borderRadius: 6,
  },
  badgeDanger: {
    fontSize: 11,
    fontWeight: 700,
    background: "#fdecea",
    color: "#b00020",
    padding: "4px 10px",
    borderRadius: 999,
  },
  badgeOk: {
    fontSize: 11,
    fontWeight: 700,
    background: theme.lime300,
    color: theme.green400,
    padding: "4px 10px",
    borderRadius: 999,
  },
  muted: { fontSize: 11, opacity: 0.65 },
};
