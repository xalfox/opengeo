import type { KpiCompare } from "../api/api";
import { theme } from "../theme";
import { DataTable } from "./DataTable";
import { EmptyState } from "./EmptyState";
import { InfoTip } from "./InfoTip";

const ROWS: Array<{ key: string; label: string }> = [
  { key: "brand_visibility_rate", label: "Visibilidad de marca" },
  { key: "mention_share_of_voice", label: "Cuota de voz (menciones)" },
  { key: "share_of_voice", label: "AEO citation SoV" },
  { key: "gap_vs_rival_pp", label: "Gap vs rival" },
  { key: "classic_sov", label: "Classic SERP SoV" },
  { key: "aio_present_rate", label: "AIO availability" },
  { key: "serp_citation_rate", label: "Brand citation in AIO" },
  { key: "llm_mention_rate", label: "LLM mentions" },
  { key: "llm_citation_rate", label: "LLM citations" },
];

function pct(n: number | undefined | null) {
  if (n == null) return "—";
  return `${(n * 100).toFixed(1)}%`;
}

function ppAlready(n: number | undefined | null) {
  if (n == null) return "—";
  const sign = n > 0 ? "+" : "";
  return `${sign}${n.toFixed(1)} pp`;
}

function ppFromFraction(n: number | undefined | null) {
  if (n == null) return "—";
  const v = n * 100;
  const sign = v > 0 ? "+" : "";
  return `${sign}${v.toFixed(1)} pp`;
}

function formatVal(key: string, n: number | undefined | null) {
  if (key === "gap_vs_rival_pp") return ppAlready(n);
  return pct(n);
}

function formatDelta(key: string, n: number | undefined | null) {
  if (key === "gap_vs_rival_pp") return ppAlready(n);
  return ppFromFraction(n);
}

type Props = {
  compare: KpiCompare | null;
  loading?: boolean;
};

export function CompareTable({ compare, loading }: Props) {
  if (loading && !compare) {
    return (
      <section style={styles.wrap}>
        <EmptyState>Cargando comparación…</EmptyState>
      </section>
    );
  }
  if (!compare) return null;

  const confidence = compare.confidence ?? "comparable";
  const showDeltas = confidence !== "incomparable" && compare.compatible !== false;

  return (
    <section style={styles.wrap}>
      <div style={styles.head}>
        <h3 style={styles.h3}>Comparación A → B</h3>
        <span
          style={
            confidence === "comparable"
              ? styles.badgeOk
              : confidence === "weak"
                ? styles.badgeWarn
                : styles.badgeDanger
          }
        >
          Confianza: {confidence}
        </span>
      </div>
      <p style={styles.meta}>
        {compare.run_a} → {compare.run_b}
        {compare.like_for_like
          ? ` · LFL SERP ${compare.like_for_like.serp_shared} · LLM ${compare.like_for_like.llm_shared}`
          : ""}
      </p>
      {!showDeltas && (
        <p style={styles.warn}>
          Comparación no comparable (modos o sets sin solape). Se ocultan los deltas.
        </p>
      )}
      <DataTable>
        <table className="data-table">
          <thead>
            <tr>
              <th>Métrica</th>
              <th className="num">Periodo A</th>
              <th className="num">Periodo B</th>
              <th className="num">Δ abs</th>
              <th>Confianza</th>
            </tr>
          </thead>
          <tbody>
            {ROWS.map((r) => {
              const a = compare.a
                ? (compare.a.totals as unknown as Record<string, number | undefined>)[r.key]
                : undefined;
              const b = (compare.b.totals as unknown as Record<string, number | undefined>)[r.key];
              const d = showDeltas ? compare.deltas?.[r.key] : null;
              return (
                <tr key={r.key}>
                  <td>
                    {r.label}
                    <InfoTip metricId={r.key} />
                  </td>
                  <td className="num">{formatVal(r.key, a)}</td>
                  <td className="num">{formatVal(r.key, b)}</td>
                  <td className="num">{d == null ? "—" : formatDelta(r.key, d)}</td>
                  <td>{confidence}</td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </DataTable>
    </section>
  );
}

const styles: Record<string, React.CSSProperties> = {
  wrap: {
    background: theme.white,
    border: `1px solid ${theme.gray300}`,
    borderRadius: theme.radius.md,
    padding: theme.space.xl,
    display: "grid",
    gap: 8,
  },
  head: { display: "flex", gap: 10, alignItems: "center", flexWrap: "wrap" },
  h3: { margin: 0, fontSize: theme.type.section, fontWeight: 600, color: theme.green400 },
  meta: { margin: 0, fontSize: theme.type.kicker, opacity: 0.7 },
  warn: { margin: 0, fontSize: theme.type.kicker, color: theme.danger },
  badgeOk: {
    fontSize: 11,
    fontWeight: 700,
    background: theme.lime300,
    color: theme.green400,
    padding: "4px 10px",
    borderRadius: 999,
  },
  badgeWarn: {
    fontSize: 11,
    fontWeight: 700,
    background: "#fff3cd",
    color: "#856404",
    padding: "4px 10px",
    borderRadius: 999,
  },
  badgeDanger: {
    fontSize: 11,
    fontWeight: 700,
    background: "#fdecea",
    color: "#b00020",
    padding: "4px 10px",
    borderRadius: 999,
  },
};
