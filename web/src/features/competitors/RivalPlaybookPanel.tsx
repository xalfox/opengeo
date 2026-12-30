import type { RivalPlaybook } from "../../shared/api/api";
import { theme } from "../../shared/theme";
import { DataTable } from "../../shared/ui/DataTable";

type Props = {
  playbook: RivalPlaybook | null;
};

export function RivalPlaybookPanel({ playbook }: Props) {
  const rows = playbook?.gaps_where_rival_wins ?? [];
  const rival = playbook?.top_rival?.domain || playbook?.rival_domain;
  const gap = playbook?.gap_vs_rival_pp;
  const gapLine =
    rival != null && typeof gap === "number"
      ? `Gap vs ${rival}: ${gap >= 0 ? "+" : ""}${gap.toFixed(2)} pp (citas de la marca − competidor tracked con más citas${
          playbook?.week ? ` · ${playbook.week}` : ""
        }).`
      : null;
  return (
    <section style={styles.wrap}>
      <h3 style={styles.heading}>Playbook: donde gana el rival</h3>
      <p style={styles.sub}>
        Gaps con top rival trackeado — prioriza contenido citable o réplica de estrategia.
      </p>
      {gapLine && <p style={styles.gap}>{gapLine}</p>}
      {rows.length === 0 && !gapLine ? (
        <p style={styles.empty}>Sin gaps con rival claro en la última corrida.</p>
      ) : rows.length === 0 ? (
        <p style={styles.empty}>Sin gaps de presencia cluster×motor; el gap de citas arriba es el KPI canónico.</p>
      ) : (
        <DataTable>
<table className="data-table">
          <thead>
            <tr>
              <th>Cluster</th>
              <th>Motor</th>
              <th>Rival</th>
              <th>Presencia</th>
              <th>Share rival</th>
            </tr>
          </thead>
          <tbody>
            {rows.slice(0, 15).map((r, i) => (
              <tr key={`${r.cluster}-${r.engine}-${r.rival_domain}-${i}`}>
                <td>{r.cluster || "—"}</td>
                <td>{r.engine || "—"}</td>
                <td>{r.rival_domain || "—"}</td>
                <td>{pct(r.presence_rate)}</td>
                <td>{pct(r.rival_share)}</td>
              </tr>
            ))}
          </tbody>
        </table>
</DataTable>
      )}
    </section>
  );
}

function pct(v?: number) {
  if (v == null || Number.isNaN(v)) return "—";
  const n = v <= 1 ? v * 100 : v;
  return `${n.toFixed(1)}%`;
}

const styles: Record<string, React.CSSProperties> = {
  wrap: { marginTop: 20 },
  heading: { margin: "0 0 4px", color: theme.green400, fontSize: 15 },
  sub: { margin: "0 0 6px", fontSize: 13, opacity: 0.75 },
  gap: { margin: "0 0 10px", fontSize: 13, fontWeight: 600, color: theme.green400 },
  empty: { margin: 0, fontSize: 13, opacity: 0.7 },
  table: { width: "100%", borderCollapse: "collapse", fontSize: 13 },
};
