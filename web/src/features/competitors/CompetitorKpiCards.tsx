import { theme } from "../../shared/theme";
import type { CompetitorKpis } from "../../shared/api/api";
import { asArray } from "../../shared/api/normalize";
import { KpiCardGrid } from "../../shared/ui/KpiCardGrid";

type Props = {
  kpis: CompetitorKpis | null;
  loading?: boolean;
};

function pct(n: number | undefined) {
  return `${((n ?? 0) * 100).toFixed(1)}%`;
}

/** gap_pp / gap_vs_*_pp arrive in percentage points (R3). */
function gapLabel(gapPp: number | null | undefined) {
  if (gapPp == null || Number.isNaN(gapPp)) return "—";
  const pts = Math.abs(gapPp).toFixed(1);
  if (gapPp > 0.05) return `+${pts} pp a favor`;
  if (gapPp < -0.05) return `−${pts} pp en contra`;
  return "Empate";
}

function deltaPp(n: number | null | undefined, alreadyPp = false) {
  if (typeof n !== "number") return null;
  const v = alreadyPp ? n : n * 100;
  const pts = Math.abs(v).toFixed(1);
  const arrow = v > 0.05 ? "▲" : v < -0.05 ? "▼" : "—";
  const sign = v > 0 ? "+" : v < 0 ? "−" : "";
  return `${arrow} ${sign}${pts}pp WoW`;
}

export function CompetitorKpiCards({ kpis, loading = false }: Props) {
  if (loading && (!kpis || !kpis.week)) {
    return (
      <KpiCardGrid
        title="Marca vs competencia"
        cards={[]}
        loading
      />
    );
  }
  if (!kpis || !kpis.week) {
    return (
      <KpiCardGrid
        title="Marca vs competencia"
        cards={[]}
        emptyMessage="Sin datos de SoV aún. Lanza una ejecución para ver Marca vs competencia."
      />
    );
  }

  const rival = kpis.top_rival;
  const gapPositive = (kpis.gap_pp ?? 0) >= 0;
  const leaderboard = asArray<CompetitorKpis["leaderboard"][number]>(kpis.leaderboard);
  const shareDelta = deltaPp(kpis.brand_share_delta);
  const gapDelta = deltaPp(kpis.gap_pp_delta, true);

  const cards = [
    {
      key: "brand",
      label: "SoV marca",
      value: pct(kpis.brand_share),
      hint: `${kpis.brand_citations} citas (semana ${kpis.week})${shareDelta ? ` · ${shareDelta}` : ""}`,
      big: true,
      metricId: "citation_share_of_voice",
    },
    {
      key: "rival",
      label: rival ? `Rival #1 · ${rival.name || rival.domain}` : "Rival #1",
      value: rival ? pct(rival.share) : "—",
      hint: rival ? `${rival.citations} citas (semana)` : "Sin rival con citas",
    },
    {
      key: "gap",
      label: "Gap vs rival",
      value: gapLabel(kpis.gap_pp ?? 0),
      hint: `${gapPositive ? "La marca por delante" : "El rival va por delante"} · mismo cálculo que Visibilidad (universo, última corrida)`,
      warn: !gapPositive,
      metricId: "gap_vs_rival_pp",
    },
    {
      key: "tracked-gap",
      label: "Gap vs rival trackeado",
      value: gapLabel(kpis.gap_vs_tracked_rival_pp ?? 0),
      hint: "Solo competidores en seguimiento. No es el gap vs rival del universo.",
      metricId: "gap_vs_tracked_rival_pp",
    },
    {
      key: "ahead",
      label: "Trackeados por delante",
      value: String(kpis.tracked_ahead ?? 0),
      hint: `${kpis.tracked_count} trackeados · ${kpis.discovered_count} descubiertos`,
    },
  ];

  return (
    <KpiCardGrid
      title="Marca vs competencia"
      subtitle={`Semana ${kpis.week} · share de citaciones AIO/LLM`}
      cards={cards}
      footer={
        leaderboard.length > 1 ? (
          <div style={styles.bars}>
            {leaderboard.map((row) => (
              <div key={row.domain} style={styles.barRow}>
                <span style={styles.barLabel}>
                  {row.is_brand ? "Marca" : row.name || row.domain}
                </span>
                <div style={styles.barTrack}>
                  <div
                    style={{
                      ...styles.barFill,
                      width: `${Math.min(100, (row.share ?? 0) * 100)}%`,
                      background: row.is_brand ? theme.lime300 : theme.green400,
                    }}
                  />
                </div>
                <span style={styles.barPct}>
                  {pct(row.share)}
                  {typeof row.share_delta === "number"
                    ? ` · ${row.share_delta >= 0 ? "+" : ""}${(row.share_delta * 100).toFixed(1)}pp`
                    : ""}
                </span>
              </div>
            ))}
          </div>
        ) : null
      }
    />
  );
}

const styles: Record<string, React.CSSProperties> = {
  bars: { display: "grid", gap: 8, marginTop: 4 },
  barRow: { display: "grid", gridTemplateColumns: "140px 1fr 90px", gap: 8, alignItems: "center" },
  barLabel: { fontSize: 12, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" },
  barTrack: { height: 8, background: theme.gray100, borderRadius: 999, overflow: "hidden" },
  barFill: { height: "100%", borderRadius: 999 },
  barPct: { fontSize: 12, textAlign: "right", fontVariantNumeric: "tabular-nums" },
};
