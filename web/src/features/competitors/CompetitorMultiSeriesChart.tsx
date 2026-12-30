import { useMemo } from "react";
import {
  CartesianGrid,
  Legend,
  Line,
  LineChart,
  ReferenceLine,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import type { CompetitorMultiSeries } from "../../shared/api/api";
import { isBrandDomain } from "../../shared/brand";
import { theme } from "../../shared/theme";
import { ChartSection } from "../../shared/ui/ChartSection";

type Annotation = { id: number; week?: string; note: string; kind: string };

type Props = {
  data: CompetitorMultiSeries | null;
  annotations?: Annotation[];
};

export function CompetitorMultiSeriesChart({ data, annotations = [] }: Props) {
  const domains = data?.domains ?? [];
  const labels = data?.labels ?? {};
  const chart = useMemo(() => data?.chart ?? [], [data]);

  if (!chart.length || !domains.length) {
    return (
      <ChartSection title="Marca vs tracked (SoV %)" height={80}>
        <p style={{ margin: 0, fontSize: 13, opacity: 0.7 }}>Sin serie multi-competidor todavía.</p>
      </ChartSection>
    );
  }

  return (
    <ChartSection title="Marca vs tracked (SoV %)" height={320}>
      <ResponsiveContainer width="100%" height={320}>
        <LineChart data={chart}>
          <CartesianGrid strokeDasharray="3 3" stroke={theme.gray300} />
          <XAxis dataKey="week" tick={{ fontSize: 12 }} />
          <YAxis tick={{ fontSize: 12 }} unit="%" />
          <Tooltip />
          <Legend wrapperStyle={{ fontSize: 12 }} />
          {domains.map((domain, i) => (
            <Line
              key={domain}
              type="monotone"
              dataKey={domain}
              name={labels[domain] || domain}
              stroke={theme.chart[i % theme.chart.length]}
              strokeWidth={isBrandDomain(domain) ? 2.5 : 1.75}
              dot={false}
              connectNulls
            />
          ))}
          {annotations
            .filter((a) => a.week)
            .map((a) => (
              <ReferenceLine
                key={a.id}
                x={a.week}
                stroke="#f59e0b"
                strokeDasharray="4 2"
                label={{ value: "📌", position: "top", fontSize: 11 }}
              />
            ))}
        </LineChart>
      </ResponsiveContainer>
    </ChartSection>
  );
}
