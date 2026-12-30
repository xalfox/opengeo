import type { CitationsSummary } from "../../shared/api/api";
import { KpiCardGrid } from "../../shared/ui/KpiCardGrid";

type Props = {
  summary: CitationsSummary | null;
  loading?: boolean;
};

function pct(n: number | undefined | null) {
  return `${((n ?? 0) * 100).toFixed(1)}%`;
}

function ppDelta(n: number | undefined | null) {
  if (n == null) return null;
  const v = n * 100;
  const sign = v > 0 ? "+" : "";
  return `${sign}${v.toFixed(1)} pp`;
}

export function CitationKpiCards({ summary, loading }: Props) {
  const delta = ppDelta(summary?.owned_delta);
  const cards = [
    {
      key: "owned",
      label: "Citas propias",
      value: summary ? String(summary.owned_citation_count) : "—",
      hint: summary
        ? `${pct(summary.owned_citation_share)} del total${delta ? ` · ${delta}` : ""}`
        : "Solo URLs de la marca",
      big: true,
      metricId: "owned_citation_count",
    },
    {
      key: "sov",
      label: "Citation SoV",
      value: summary ? pct(summary.citation_share_of_voice) : "—",
      hint: summary
        ? `Universo ${summary.total_citation_count ?? "—"} · SERP ${summary.serp_own ?? 0}/${summary.serp_universe ?? 0} · LLM ${summary.llm_own ?? 0}/${summary.llm_universe ?? 0}`
        : "la marca / universo de citas",
      metricId: "citation_share_of_voice",
    },
    {
      key: "urls",
      label: "URLs propias",
      value: summary ? String(summary.owned_unique_urls) : "—",
      hint: "URLs distintas citadas",
      metricId: "owned_unique_urls",
    },
    {
      key: "comp",
      label: "Resto del universo",
      value: summary ? String(summary.competitor_citation_count) : "—",
      hint: "Citas que no son propias, mismo denominador SERP+LLM",
    },
    {
      key: "mention",
      label: "Cuota de menciones",
      value: summary ? pct(summary.mention_share_of_voice) : "—",
      hint: "Mención de marca, distinta de la cita con enlace",
      metricId: "mention_share_of_voice",
    },
  ];

  const period =
    summary?.period != null
      ? `${summary.grain === "month" ? "Mes" : "Semana"} ${summary.period}${summary.partial ? " (parcial)" : ""} · SERP+LLM`
      : loading
        ? "Cargando…"
        : undefined;

  return (
    <KpiCardGrid
      title="Citas del periodo"
      subtitle={period}
      cards={summary || loading ? cards : []}
      loading={Boolean(loading && !summary)}
      emptyMessage="Sin resumen de citas"
    />
  );
}
