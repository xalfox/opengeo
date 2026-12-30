import type { OpportunitySummary } from "../../shared/api/api";
import { KpiCardGrid } from "../../shared/ui/KpiCardGrid";

type Props = {
  summary: OpportunitySummary | null;
  loading?: boolean;
};

export function OpportunityKpiCards({ summary, loading }: Props) {
  const freshest =
    summary?.last_source_run_id != null
      ? `Último run ${summary.last_source_run_id}`
      : undefined;
  const olderHint =
    summary?.open_older != null && summary.open_older > 0
      ? ` · ${summary.open_older} antiguas`
      : "";
  const cards = [
    {
      key: "open",
      label: "Abiertas",
      value: summary ? String(summary.open) : "—",
      hint: summary
        ? `${summary.total} total${
            summary.open_latest_run != null ? ` · ${summary.open_latest_run} último run` : ""
          }${olderHint}`
        : "Volumen pendiente",
      big: true,
    },
    {
      key: "progress",
      label: "En curso",
      value: summary ? String(summary.in_progress) : "—",
      hint: "Aprobadas / en trabajo",
    },
    {
      key: "resolved",
      label: "Resueltas",
      value: summary ? String(summary.resolved) : "—",
      hint: summary
        ? `${summary.done} hechas · ${summary.dismissed} descartadas`
        : "Hechas + descartadas",
    },
    {
      key: "impact",
      label: "Impacto medio (abiertas)",
      value: summary?.avg_impact_open != null ? summary.avg_impact_open.toFixed(2) : "—",
      hint: freshest || "Promedio impact_score",
    },
  ];

  return (
    <KpiCardGrid
      title="Resumen de oportunidades"
      subtitle={
        loading
          ? "Actualizando…"
          : summary?.cadence
            ? `Cadencia: ${summary.cadence}`
            : undefined
      }
      cards={cards}
      loading={loading && !summary}
    />
  );
}
