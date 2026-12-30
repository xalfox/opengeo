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
import type { ClusterEngine } from "../../shared/api/api";
import { ChartSection } from "../../shared/ui/ChartSection";

type Props = {
  data: ClusterEngine[];
  cluster: string;
  engine: string;
  onClusterChange: (v: string) => void;
  onEngineChange: (v: string) => void;
  clusters: string[];
  engines: string[];
  scopeLabel?: string;
};

export function SovChart({
  data,
  cluster,
  engine,
  onClusterChange,
  onEngineChange,
  clusters,
  engines,
  scopeLabel,
}: Props) {
  const chartData = useMemo(() => {
    return [...data]
      .filter((d) => (!cluster || d.cluster === cluster) && (!engine || d.engine === engine))
      .reverse()
      .map((d) => ({
        week: d.week,
        presence: Math.round((d.presence_rate ?? 0) * 1000) / 10,
        citation: Math.round((d.citation_share ?? 0) * 1000) / 10,
      }));
  }, [data, cluster, engine]);

  const filters = (
    <div style={styles.filters}>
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
    <ChartSection
      title="Evolución SoV (semanal)"
      subtitle={scopeLabel ? `KPIs/Gaps: ${scopeLabel}` : undefined}
      actions={filters}
      height={320}
    >
      <ResponsiveContainer width="100%" height={320}>
        <LineChart data={chartData}>
          <CartesianGrid strokeDasharray="3 3" stroke={theme.gray300} />
          <XAxis dataKey="week" tick={{ fontSize: 12 }} />
          <YAxis unit="%" domain={[0, 100]} tick={{ fontSize: 12 }} />
          <Tooltip />
          <Legend wrapperStyle={{ fontSize: 12 }} />
          <Line
            type="monotone"
            dataKey="presence"
            name="Presence rate"
            stroke={theme.chart[0]}
            strokeWidth={2}
            dot={false}
          />
          <Line
            type="monotone"
            dataKey="citation"
            name="Citation share"
            stroke={theme.chart[1]}
            strokeWidth={2}
            dot={false}
          />
        </LineChart>
      </ResponsiveContainer>
    </ChartSection>
  );
}

const styles: Record<string, React.CSSProperties> = {
  filters: { display: "flex", gap: 12, flexWrap: "wrap", fontSize: 13 },
};
