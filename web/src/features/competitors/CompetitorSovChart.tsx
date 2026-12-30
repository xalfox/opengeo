import { useMemo } from "react";
import {
  CartesianGrid,
  Legend,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { theme } from "../../shared/theme";
import type { CompetitorSeriesPoint } from "../../shared/api/api";
import { ChartSection } from "../../shared/ui/ChartSection";

type Props = {
  series: CompetitorSeriesPoint[];
  cluster: string;
  engine: string;
  onClusterChange: (v: string) => void;
  onEngineChange: (v: string) => void;
};

export function CompetitorSovChart({
  series,
  cluster,
  engine,
  onClusterChange,
  onEngineChange,
}: Props) {
  const clusters = useMemo(
    () => Array.from(new Set(series.map((s) => s.cluster).filter(Boolean))),
    [series],
  );
  const engines = useMemo(
    () => Array.from(new Set(series.map((s) => s.engine).filter(Boolean))),
    [series],
  );

  const chartData = useMemo(() => {
    const filtered = series.filter(
      (d) => (!cluster || d.cluster === cluster) && (!engine || d.engine === engine),
    );
    const byWeek = new Map<string, { week: string; citations: number; share: number; n: number }>();
    for (const row of filtered) {
      const cur = byWeek.get(row.week) ?? { week: row.week, citations: 0, share: 0, n: 0 };
      cur.citations += Number(row.citations) || 0;
      cur.share += Number(row.share) || 0;
      cur.n += 1;
      byWeek.set(row.week, cur);
    }
    return Array.from(byWeek.values())
      .sort((a, b) => a.week.localeCompare(b.week))
      .map((r) => ({
        week: r.week,
        citations: r.citations,
        share: Math.round((r.n ? r.share / r.n : 0) * 1000) / 10,
      }));
  }, [series, cluster, engine]);

  const filters = (
    <div style={{ display: "flex", gap: 12, flexWrap: "wrap", fontSize: 13 }}>
      <label>
        Cluster{" "}
        <select value={cluster} onChange={(e) => onClusterChange(e.target.value)}>
          <option value="">Todos</option>
          {clusters.map((c) => (
            <option key={c} value={c}>
              {c}
            </option>
          ))}
        </select>
      </label>
      <label>
        Motor{" "}
        <select value={engine} onChange={(e) => onEngineChange(e.target.value)}>
          <option value="">Todos</option>
          {engines.map((e) => (
            <option key={e} value={e}>
              {e}
            </option>
          ))}
        </select>
      </label>
    </div>
  );

  return (
    <ChartSection title="Evolución SoV" actions={filters} height={320}>
      {chartData.length ? (
        <ResponsiveContainer width="100%" height={320}>
          <LineChart data={chartData}>
            <CartesianGrid strokeDasharray="3 3" stroke={theme.gray300} />
            <XAxis dataKey="week" tick={{ fontSize: 12 }} />
            <YAxis yAxisId="left" tick={{ fontSize: 12 }} />
            <YAxis yAxisId="right" orientation="right" tick={{ fontSize: 12 }} unit="%" />
            <Tooltip />
            <Legend wrapperStyle={{ fontSize: 12 }} />
            <Line
              yAxisId="left"
              type="monotone"
              dataKey="citations"
              name="Citas"
              stroke={theme.chart[0]}
              strokeWidth={2}
              dot={false}
            />
            <Line
              yAxisId="right"
              type="monotone"
              dataKey="share"
              name="Share %"
              stroke={theme.chart[2]}
              strokeWidth={2}
              dot={false}
            />
          </LineChart>
        </ResponsiveContainer>
      ) : (
        <p style={{ margin: 0, fontSize: 13, opacity: 0.7 }}>Sin serie temporal para este dominio.</p>
      )}
    </ChartSection>
  );
}
