import { useEffect, useMemo, useState } from "react";
import {
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  Legend,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { formatClusterLabel } from "../../shared/clusters";
import { api, type ClusterSummary, type SerpSovRow } from "../../shared/api/api";
import { BRAND_NAME, isBrandDomain } from "../../shared/brand";
import { theme } from "../../shared/theme";
import { ChartSection } from "../../shared/ui/ChartSection";

type Props = {
  clusters: ClusterSummary[];
};

function defaultCluster(clusters: ClusterSummary[], rows: SerpSovRow[]): string {
  const ids = clusters.map((c) => c.id);
  const withRows = ids.find((id) => rows.some((r) => r.cluster === id));
  if (withRows) return withRows;
  const withClassic = clusters.find((c) => (c.classic_sov ?? 0) > 0);
  return withClassic?.id ?? ids[0] ?? "";
}

export function SerpSovChart({ clusters }: Props) {
  const clusterIds = useMemo(() => clusters.map((c) => c.id), [clusters]);
  const [cluster, setCluster] = useState("");
  const [rows, setRows] = useState<SerpSovRow[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [bootstrapped, setBootstrapped] = useState(false);

  useEffect(() => {
    if (!clusterIds.length || bootstrapped) return;
    let cancelled = false;
    (async () => {
      try {
        const all = await api.serpSov({ weeks: 4 });
        if (cancelled) return;
        setCluster((prev) =>
          prev && clusterIds.includes(prev) ? prev : defaultCluster(clusters, all),
        );
        setBootstrapped(true);
      } catch {
        if (!cancelled) {
          setCluster(clusterIds[0] ?? "");
          setBootstrapped(true);
        }
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [clusters, clusterIds, bootstrapped]);

  useEffect(() => {
    if (!cluster) return;
    let cancelled = false;
    (async () => {
      try {
        setError(null);
        const data = await api.serpSov({ cluster, weeks: 4 });
        if (!cancelled) setRows(data);
      } catch (e) {
        if (!cancelled) setError(e instanceof Error ? e.message : "Error cargando SERP SoV");
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [cluster]);

  const chartData = useMemo(() => {
    const latestWeek = rows[0]?.week;
    if (!latestWeek) return [];
    return rows
      .filter((r) => r.week === latestWeek)
      .sort((a, b) => b.sov - a.sov)
      .slice(0, 8)
      .map((r) => ({
        domain: isBrandDomain(r.domain) ? BRAND_NAME : r.domain.replace(/^www\./, "").slice(0, 18),
        sov: Math.round(r.sov * 1000) / 10,
        isBrand: isBrandDomain(r.domain),
      }));
  }, [rows]);

  const clusterSelect = (
    <label style={{ fontSize: 13 }}>
      Cluster{" "}
      <select value={cluster} onChange={(e) => setCluster(e.target.value)}>
        {clusterIds.map((c) => {
          const meta = clusters.find((x) => x.id === c);
          return (
            <option key={c} value={c}>
              {formatClusterLabel(c, meta?.label)}
            </option>
          );
        })}
      </select>
    </label>
  );

  return (
    <ChartSection
      title="SERP clásico — Share of Voice"
      subtitle="Ponderado por posición orgánica (top-20) × volumen"
      actions={clusterSelect}
      height={320}
    >
      {error && <p style={{ color: theme.danger, margin: 0 }}>{error}</p>}
      {!chartData.length ? (
        <p style={{ opacity: 0.6, fontSize: 13, margin: 0 }}>
          Sin datos orgánicos todavía. Ejecuta un run SERP con `--mode serp`.
        </p>
      ) : (
        <ResponsiveContainer width="100%" height={320}>
          <BarChart data={chartData} layout="vertical" margin={{ left: 8, right: 16 }}>
            <CartesianGrid strokeDasharray="3 3" stroke={theme.gray300} />
            <XAxis type="number" unit="%" domain={[0, "auto"]} tick={{ fontSize: 12 }} />
            <YAxis type="category" dataKey="domain" width={140} tick={{ fontSize: 12 }} />
            <Tooltip formatter={(v: number) => `${v}%`} />
            <Legend wrapperStyle={{ fontSize: 12 }} />
            <Bar dataKey="sov" name="Classic SoV" radius={[0, 4, 4, 0]}>
              {chartData.map((entry) => (
                <Cell
                  key={entry.domain}
                  fill={entry.isBrand ? theme.lime300 : theme.green400}
                />
              ))}
            </Bar>
          </BarChart>
        </ResponsiveContainer>
      )}
    </ChartSection>
  );
}
