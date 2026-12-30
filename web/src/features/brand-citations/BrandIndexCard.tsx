import type { BrandCitationSummary } from "../../shared/api/api";
import { KpiCardGrid } from "../../shared/ui/KpiCardGrid";

function signed(value: number | null | undefined): string {
  if (value == null) return "—";
  const sign = value > 0 ? "+" : "";
  return `${sign}${value}`;
}

export function BrandIndexCard({
  summary,
  loading,
}: {
  summary?: BrandCitationSummary | null;
  loading?: boolean;
}) {
  const label = summary?.label || "Índice Google AI Overview, España";
  if (!summary?.available) {
    return (
      <KpiCardGrid
        title={label}
        subtitle={summary?.note || "Distinto del Citation SoV de los prompts."}
        cards={[]}
        loading={loading}
        emptyMessage={
          summary?.note ||
          "Sin snapshot del índice para este periodo. Distinto del Citation SoV de los prompts."
        }
      />
    );
  }

  const previous = summary.previous_week ? `vs ${summary.previous_week}` : "sin snapshot anterior";
  const cards = [
    {
      key: "mentions",
      label: "Citas en el índice",
      value: String(summary.total_mentions ?? "—"),
      hint: summary.delta_mentions == null ? previous : `${signed(summary.delta_mentions)} ${previous}`,
      big: true,
      metricId: "brand_index_mentions",
    },
    {
      key: "volume",
      label: "Volumen de búsqueda AI",
      value: String(summary.ai_search_volume ?? "—"),
      metricId: "brand_index_ai_volume",
    },
    {
      key: "urls",
      label: "URLs propias",
      value: String(summary.unique_owned_urls ?? "—"),
      hint:
        summary.new_urls == null
          ? "URLs distintas guardadas"
          : `Altas ${summary.new_urls} · bajas ${summary.lost_urls ?? 0}`,
      metricId: "brand_index_urls",
    },
    {
      key: "coverage",
      label: "Cobertura del detalle",
      value: summary.coverage_text || "—",
      hint: summary.truncated ? "Tope de filas del snapshot" : "Detalle completo",
      metricId: "brand_index_coverage",
    },
  ];

  const week = summary.week ? `Semana ${summary.week}` : undefined;
  return (
    <KpiCardGrid
      title={label}
      subtitle={[week, summary.note].filter(Boolean).join(" · ")}
      cards={cards}
    />
  );
}
