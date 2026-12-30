import { useMemo, useState } from "react";
import { theme } from "../../shared/theme";
import type { GapRow } from "../../shared/api/api";
import { DataTable } from "../../shared/ui/DataTable";
import { SavedViewsBar } from "../../shared/ui/SavedViewsBar";

type Props = {
  gaps: GapRow[];
  threshold: number;
  onSelect?: (gap: GapRow) => void;
  onTrackCompetitor?: (domain: string) => void | Promise<void>;
  onCreateOpportunity?: (gap: GapRow) => void | Promise<void>;
  scopeLabel?: string;
  loading?: boolean;
};

function num(n: number | string | null | undefined, fallback = 0): number {
  const v = Number(n);
  return Number.isFinite(v) ? v : fallback;
}

function pct(n: number | string | null | undefined) {
  return `${(num(n) * 100).toFixed(1)}%`;
}

export function GapsTable({
  gaps,
  threshold,
  onSelect,
  onTrackCompetitor,
  onCreateOpportunity,
  scopeLabel,
  loading,
}: Props) {
  const [creatingKey, setCreatingKey] = useState<string | null>(null);
  const [engineFilter, setEngineFilter] = useState("");
  const visible = useMemo(
    () => (engineFilter ? gaps.filter((g) => g.engine === engineFilter) : gaps),
    [gaps, engineFilter],
  );

  return (
    <section style={styles.wrap}>
      <SavedViewsBar
        scope="gaps"
        filters={{ engine: engineFilter }}
        onApply={(f) => setEngineFilter(String(f.engine ?? ""))}
      />
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "baseline", gap: 8 }}>
        <h2 style={styles.heading}>
          Gaps de presencia (&lt; {Math.round(threshold * 100)}%)
        </h2>
        <span style={{ fontSize: 12, opacity: 0.65 }}>
          Presencia por cluster y motor. No es el gap de cuota vs rival.
          {scopeLabel ? ` · ${scopeLabel}` : ""}
        </span>
      </div>
      {loading && <p style={{ margin: 0, opacity: 0.6, fontSize: 13 }}>Cargando gaps…</p>}
      {!loading && !gaps.length && (
        <p style={{ margin: 0, opacity: 0.6, fontSize: 13 }}>Sin gaps detectados todavía.</p>
      )}
      <DataTable>
<table className="data-table">
        <thead>
          <tr>
            <th>Cluster</th>
            <th>Motor</th>
            <th>Presence</th>
            <th>Top competidor</th>
            <th></th>
          </tr>
        </thead>
        <tbody>
          {visible.map((g) => {
            const key = `${g.cluster}-${g.engine}`;
            return (
              <tr
                key={key}
                onClick={onSelect ? () => onSelect(g) : undefined}
                style={onSelect ? styles.rowClickable : undefined}
              >
                <td>{g.cluster}</td>
                <td>{g.engine}</td>
                <td
                  style={{
                    background: g.presence_rate < threshold ? theme.lime300 : "transparent",
                    fontWeight: 600,
                  }}
                >
                  {pct(g.presence_rate)}
                </td>
                <td>
                  {g.top_competitor ? (
                    <span style={{ display: "inline-flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
                      <span>
                        {g.top_competitor} ({pct(g.top_competitor_share ?? 0)})
                      </span>
                      {g.top_competitor_status && g.top_competitor_status !== "unknown" && (
                        <span
                          style={{
                            ...styles.badge,
                            background:
                              g.top_competitor_status === "tracked" ? theme.lime300 : theme.gray100,
                          }}
                          title={
                            g.top_competitor_status === "tracked"
                              ? "Competidor dado de alta"
                              : "Competidor detectado"
                          }
                        >
                          {g.top_competitor_status === "tracked" ? "tracked" : "discovered"}
                        </span>
                      )}
                      {onTrackCompetitor && g.top_competitor_status !== "tracked" && (
                        <button
                          type="button"
                          style={styles.trackBtn}
                          onClick={(e) => {
                            e.stopPropagation();
                            void onTrackCompetitor(g.top_competitor!);
                          }}
                        >
                          Trackear
                        </button>
                      )}
                    </span>
                  ) : (
                    "—"
                  )}
                </td>
                <td>
                  <span style={{ display: "inline-flex", alignItems: "center", gap: 6, flexWrap: "wrap" }}>
                    {g.aeo_divergence && (
                      <span
                        style={styles.badge}
                        title={`Rank orgánico ~${num(g.organic_rank).toFixed(0)} sin citación AIO`}
                      >
                        AEO gap
                      </span>
                    )}
                    {onCreateOpportunity && (
                      <button
                        type="button"
                        style={styles.trackBtn}
                        disabled={creatingKey === key}
                        onClick={(e) => {
                          e.stopPropagation();
                          setCreatingKey(key);
                          void Promise.resolve(onCreateOpportunity(g)).finally(() => setCreatingKey(null));
                        }}
                      >
                        {creatingKey === key ? "…" : "Crear oportunidad"}
                      </button>
                    )}
                  </span>
                </td>
              </tr>
            );
          })}
          {!gaps.length && (
            <tr>
              <td colSpan={5}>Sin gaps detectados todavía.</td>
            </tr>
          )}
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
    borderRadius: 12,
    padding: 16,
  },
  heading: { marginTop: 0, color: theme.green400 },
  table: { width: "100%", borderCollapse: "collapse" as const, fontSize: 14 },
  rowClickable: { cursor: "pointer" },
  badge: {
    fontSize: 10,
    background: theme.lime300,
    padding: "2px 8px",
    borderRadius: 999,
    fontWeight: 600,
  },
  trackBtn: {
    fontSize: 11,
    fontWeight: 600,
    border: `1px solid ${theme.green400}`,
    background: theme.white,
    color: theme.green400,
    borderRadius: 6,
    padding: "2px 8px",
    cursor: "pointer",
    fontFamily: theme.font,
  },
};
