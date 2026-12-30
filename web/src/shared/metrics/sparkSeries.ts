import type { ClusterEngine } from "../api/api";
import type { KpiSparkSeries } from "../ui/KpiBar";

/** Aggregate /api/sov rows into weekly sparkline series (oldest → newest). */
export function buildKpiSparkSeries(rows: ClusterEngine[], maxWeeks = 8): KpiSparkSeries {
  if (!Array.isArray(rows) || !rows.length) return {};

  type Acc = { presenceNum: number; presenceDen: number; citeNum: number; citeDen: number };
  const byWeek = new Map<string, Acc>();

  for (const row of rows) {
    const week = row.week;
    if (!week) continue;
    const acc = byWeek.get(week) || { presenceNum: 0, presenceDen: 0, citeNum: 0, citeDen: 0 };
    const prompts = Number(row.prompts) || 0;
    const visible = Number(row.prompts_visible) || 0;
    const presence = Number(row.presence_rate);
    const cite = Number(row.citation_share);
    if (prompts > 0) {
      acc.presenceDen += prompts;
      acc.presenceNum += Number.isFinite(visible) ? visible : presence * prompts;
    } else if (Number.isFinite(presence)) {
      acc.presenceDen += 1;
      acc.presenceNum += presence;
    }
    if (Number.isFinite(cite)) {
      acc.citeDen += 1;
      acc.citeNum += cite;
    }
    byWeek.set(week, acc);
  }

  const weeks = [...byWeek.keys()].sort();
  const recent = weeks.slice(-maxWeeks);
  const presence: number[] = [];
  const citation: number[] = [];
  for (const w of recent) {
    const acc = byWeek.get(w)!;
    presence.push(acc.presenceDen ? acc.presenceNum / acc.presenceDen : 0);
    citation.push(acc.citeDen ? acc.citeNum / acc.citeDen : 0);
  }

  return {
    brand_visibility_rate: presence,
    share_of_voice: citation,
    citation_share_of_voice: citation,
    // Mention SoV lacks a weekly view; reuse presence as directional proxy when available.
    mention_share_of_voice: presence.length >= 2 ? presence : undefined,
  };
}
