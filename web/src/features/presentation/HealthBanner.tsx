import type { PresentationHealth } from "../../shared/api/api";
import { theme } from "../../shared/theme";

type Props = {
  health: PresentationHealth | null;
  loading?: boolean;
  extra?: string;
};

/** Punto 5: banner de salud arriba de cada vista (cobertura, huecos, errores, comparabilidad). */
export function HealthBanner({ health, loading, extra }: Props) {
  if (loading && !health) {
    return (
      <div style={styles.wrap}>
        <span style={styles.muted}>Cargando salud del dato…</span>
      </div>
    );
  }
  if (!health) {
    return (
      <div style={styles.wrap}>
        <span style={styles.title}>Salud del dato</span>
        <span style={styles.muted}>Sin datos de salud para esta semana.</span>
      </div>
    );
  }

  const coveragePct =
    typeof health.coverage === "number" ? `${(health.coverage * 100).toFixed(1)} %` : "—";
  const prevCoveragePct =
    typeof health.prev_coverage === "number"
      ? `${(health.prev_coverage * 100).toFixed(1)} %`
      : "—";

  return (
    <div style={styles.wrap}>
      <span style={styles.title}>Salud del dato</span>
      <span style={styles.chipStrong}>Semana {health.week ?? "—"}</span>
      {health.status ? (
        <span style={health.status === "ok" ? styles.badgeOk : styles.badgeWarn}>
          Run {health.status === "ok" ? "ok" : health.status}
        </span>
      ) : null}
      <span style={styles.chip} title="Cobertura D2-A de la corrida (prompts ejecutados / planificados)">
        Cobertura {coveragePct}
      </span>
      <span style={styles.chip} title="Prompts sin respuesta válida en la semana">
        Huecos {health.huecos ?? "—"}
      </span>
      <span style={styles.chip} title="Eventos de error registrados en la corrida">
        Errores {health.error_events ?? "—"}
      </span>
      <span style={health.comparable_to_previous ? styles.badgeOk : styles.badgeWarn}>
        {health.comparable_to_previous
          ? "Comparable con semana previa"
          : "No comparable con semana previa · deltas ocultos"}
      </span>
      {health.prev_week && (
        <span style={styles.muted}>
          Anterior: {health.prev_week}
          {health.prev_status ? ` (${health.prev_status})` : ""} · cobertura {prevCoveragePct}
        </span>
      )}
      {extra ? <span style={styles.muted}>{extra}</span> : null}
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
  chipStrong: {
    fontSize: 11,
    fontWeight: 700,
    background: theme.green400,
    color: theme.white,
    padding: "4px 10px",
    borderRadius: 999,
  },
  chip: {
    fontSize: 11,
    background: theme.gray100,
    padding: "4px 8px",
    borderRadius: 6,
  },
  badgeOk: {
    fontSize: 11,
    fontWeight: 700,
    background: theme.lime300,
    color: theme.green400,
    padding: "4px 10px",
    borderRadius: 999,
  },
  badgeWarn: {
    fontSize: 11,
    fontWeight: 700,
    background: "#fff3cd",
    color: "#856404",
    padding: "4px 10px",
    borderRadius: 999,
  },
  muted: { fontSize: 11, opacity: 0.65 },
};
