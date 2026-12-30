import { useEffect, useMemo, useState } from "react";
import {
  Area,
  CartesianGrid,
  ComposedChart,
  Legend,
  Line,
  ReferenceLine,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { api, type PresentationSeries } from "../../shared/api/api";
import { theme } from "../../shared/theme";
import { ChartSection } from "../../shared/ui/ChartSection";
import { engineLabel, sortEngines } from "./format";

type Annotation = { id: number; week?: string; note: string; kind: string };

type Props = {
  prefix: string;
  weeks?: number;
  /** Cap series at this closed week (excludes newer partial weeks). */
  throughWeek?: string | null;
  annotations?: Annotation[];
};

type Point = {
  week: string;
  semanal: number | null;
  mma4: number | null;
  band: [number, number] | undefined;
  n: number;
  k: number;
  low_sample: boolean;
};

function toPercent(v: number | null | undefined): number | null {
  return typeof v === "number" && Number.isFinite(v) ? Math.round(v * 1000) / 10 : null;
}

function engineChart(engine: string, points: PresentationSeries["engines"][number]["points"]): Point[] {
  return points.map((p) => ({
    week: p.week,
    semanal: toPercent(p.p),
    mma4: toPercent(p.mma4),
    band:
      typeof p.lo === "number" && typeof p.hi === "number"
        ? [Math.round(p.lo * 1000) / 10, Math.round(p.hi * 1000) / 10]
        : undefined,
    n: p.n,
    k: p.k,
    low_sample: p.low_sample,
  }));
}

function ChartTooltip({ active, payload, label }: {
  active?: boolean;
  payload?: Array<{ payload: Point }>;
  label?: string;
}) {
  if (!active || !payload?.length) return null;
  const p = payload[0].payload;
  return (
    <div style={styles.tooltip}>
      <strong>Semana {label}</strong>
      <span>
        Semanal: {p.semanal == null ? "—" : `${p.semanal.toLocaleString("es-ES")} %`}
      </span>
      <span>MMA4: {p.mma4 == null ? "—" : `${p.mma4.toLocaleString("es-ES")} %`}</span>
      <span>
        {p.k}/{p.n} prompts{p.low_sample ? " · muestra baja (n&lt;10)" : ""}
      </span>
    </div>
  );
}

/**
 * Punto 4: serie semanal por motor — MMA4 gruesa en primer plano, dato semanal
 * como línea fina de fondo y banda lo–hi (Wilson 95%) cuando es viable.
 * Punto 2: un chart por motor; nunca serie combinada de motores.
 */
export function SeriesChart({ prefix, weeks = 12, throughWeek, annotations = [] }: Props) {
  const [brand, setBrand] = useState(false);
  const [data, setData] = useState<PresentationSeries | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    (async () => {
      try {
        setLoading(true);
        const d = await api.presentationSeries({
          prefix: prefix || undefined,
          weeks,
          brand,
          through_week: throughWeek || undefined,
        });
        if (!cancelled) {
          setData(d);
          setError(null);
        }
      } catch (e) {
        if (!cancelled) setError(e instanceof Error ? e.message : "Error cargando series");
      } finally {
        if (!cancelled) setLoading(false);
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [prefix, weeks, brand, throughWeek]);

  const engineOrder = useMemo(() => sortEngines(data?.engines.map((e) => e.engine) ?? []), [data]);

  return (
    <ChartSection
      title="Evolución semanal por motor"
      subtitle={`MMA4 (media móvil de 4 semanas) en primer plano · dato semanal de fondo · banda IC95% · ${
        brand ? "marca" : "no marca"
      }`}
      actions={
        <div style={styles.toggle} role="group" aria-label="Bloque de la serie">
          <button
            type="button"
            style={{
              ...styles.toggleBtn,
              background: !brand ? theme.green400 : theme.white,
              color: !brand ? theme.white : theme.black,
              fontWeight: !brand ? 600 : 400,
            }}
            onClick={() => setBrand(false)}
          >
            No marca
          </button>
          <button
            type="button"
            style={{
              ...styles.toggleBtn,
              background: brand ? theme.green400 : theme.white,
              color: brand ? theme.white : theme.black,
              fontWeight: brand ? 600 : 400,
            }}
            onClick={() => setBrand(true)}
          >
            Marca
          </button>
        </div>
      }
    >
      {error && <p style={styles.error}>{error}</p>}
      {loading && !data && <p style={styles.loading}>Cargando series…</p>}
      {data && !data.engines.length && (
        <p style={styles.loading}>Sin datos de serie para esta selección.</p>
      )}
      <div style={styles.grid}>
        {data?.engines
          .slice()
          .sort((a, b) => engineOrder.indexOf(a.engine) - engineOrder.indexOf(b.engine))
          .map((e) => {
            const chartData = engineChart(e.engine, e.points);
            const hasBand = chartData.some((p) => p.band != null);
            return (
              <div key={e.engine} style={styles.cell}>
                <p style={styles.cellTitle}>{engineLabel(e.engine)}</p>
                <ResponsiveContainer width="100%" height={180}>
                  <ComposedChart data={chartData} margin={{ top: 4, right: 8, bottom: 0, left: -18 }}>
                    <CartesianGrid strokeDasharray="3 3" stroke={theme.gray300} />
                    <XAxis dataKey="week" tick={{ fontSize: 12 }} />
                    <YAxis unit="%" domain={[0, 100]} tick={{ fontSize: 12 }} />
                    <Tooltip content={<ChartTooltip />} />
                    {hasBand && (
                      <Area
                        dataKey="band"
                        name="IC95%"
                        stroke="none"
                        fill={theme.green400}
                        fillOpacity={0.08}
                        isAnimationActive={false}
                        activeDot={false}
                        legendType="none"
                      />
                    )}
                    <Line
                      type="monotone"
                      dataKey="semanal"
                      name="Semanal"
                      stroke={theme.gray300}
                      strokeWidth={1.5}
                      dot={{ r: 2, fill: theme.gray300 }}
                      isAnimationActive={false}
                    />
                    <Line
                      type="monotone"
                      dataKey="mma4"
                      name="MMA4"
                      stroke={theme.green400}
                      strokeWidth={3}
                      dot={false}
                      connectNulls={false}
                      isAnimationActive={false}
                    />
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
                    <Legend wrapperStyle={{ fontSize: 12 }} />
                  </ComposedChart>
                </ResponsiveContainer>
              </div>
            );
          })}
      </div>
    </ChartSection>
  );
}

const styles: Record<string, React.CSSProperties> = {
  toggle: { display: "flex", gap: 6 },
  toggleBtn: {
    fontSize: 12,
    border: `1px solid ${theme.gray300}`,
    borderRadius: 999,
    padding: "4px 12px",
    cursor: "pointer",
    fontFamily: theme.font,
  },
  error: { margin: 0, color: theme.danger, fontSize: 13 },
  loading: { margin: 0, opacity: 0.6, fontSize: 13 },
  grid: {
    display: "grid",
    gridTemplateColumns: "repeat(auto-fill, minmax(320px, 1fr))",
    gap: 12,
  },
  cell: {
    border: `1px solid ${theme.gray300}`,
    borderRadius: theme.radius.sm,
    padding: "6px 8px 2px",
  },
  cellTitle: {
    margin: "2px 2px 4px",
    fontSize: 13,
    fontWeight: 600,
    color: theme.green400,
  },
  tooltip: {
    background: theme.white,
    border: `1px solid ${theme.gray300}`,
    borderRadius: 8,
    padding: "8px 10px",
    display: "grid",
    gap: 2,
    fontSize: 12,
  },
};
