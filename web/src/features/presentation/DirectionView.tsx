import { useEffect, useState } from "react";
import { api, type PresentationDirection } from "../../shared/api/api";
import { theme } from "../../shared/theme";
import { HealthBanner } from "./HealthBanner";
import { deltaPpLabel, deltaTone, engineLabel, pctWithCi } from "./format";

type Props = {
  week: string | null;
};

function toneColor(tone: "up" | "down" | "flat"): string {
  if (tone === "up") return theme.success;
  if (tone === "down") return theme.danger;
  return theme.black;
}

/** Δ en número de citas → "▲ +3 citas" (propio − rival de la semana). */
function deltaCountLabel(delta: number | null | undefined): string | null {
  if (typeof delta !== "number" || !Number.isFinite(delta)) return null;
  const arrow = delta > 0 ? "▲" : delta < 0 ? "▼" : "—";
  const sign = delta > 0 ? "+" : delta < 0 ? "−" : "";
  return `${arrow} ${sign}${Math.abs(delta)} ${Math.abs(delta) === 1 ? "cita" : "citas"}`;
}

/**
 * Punto 6: vista dirección — 3 números por motor (nunca agregado combinado):
 * presencia no marca · Δ citas vs rival principal · tendencia 4 semanas.
 */
export function DirectionView({ week }: Props) {
  const [data, setData] = useState<PresentationDirection | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    (async () => {
      try {
        setLoading(true);
        const d = await api.presentationDirection(week ? { week } : {});
        if (!cancelled) {
          setData(d);
          setError(null);
        }
      } catch (e) {
        if (!cancelled) setError(e instanceof Error ? e.message : "Error cargando dirección");
      } finally {
        if (!cancelled) setLoading(false);
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [week]);

  return (
    <>
      <HealthBanner health={data?.health ?? null} loading={loading} extra="Vista: dirección" />
      {error && <p style={styles.error}>{error}</p>}
      {loading && !data && <p style={styles.loading}>Cargando vista dirección…</p>}
      {data && !data.engines.length && (
        <p style={styles.loading}>Sin datos de dirección para esta semana.</p>
      )}
      {data?.engines.map((e) => {
        const low = e.presence.low_sample;
        const trend = e.trend_4w_pp;
        const trendLabel = !low ? deltaPpLabel(trend) : null;
        const trendTone = deltaTone(!low ? trend : null);
        const rivalDelta = e.rival ? deltaCountLabel(e.rival.delta_citations_week) : null;
        const rivalTone = e.rival ? deltaTone(e.rival.delta_citations_week) : "flat";

        return (
          <section key={e.engine} style={styles.card}>
            <header style={styles.cardHead}>
              <h2 style={styles.engine}>{engineLabel(e.engine)}</h2>
              {low ? (
                <span style={styles.lowBadge} title="n &lt; 10: valor orientativo, sin flecha de tendencia">
                  muestra baja (n&lt;10)
                </span>
              ) : null}
            </header>
            <div style={styles.numbers}>
              <div style={styles.number}>
                <span style={styles.numberLabel}>Presencia no marca</span>
                <span style={{ ...styles.numberValue, color: low ? theme.gray300 : theme.black }}>
                  {e.presence.p == null ? "—" : pctWithCi(e.presence)}
                </span>
                <span style={styles.numberSub}>
                  {e.presence.k}/{e.presence.n} prompts · n = {e.presence.n}
                </span>
              </div>
              <div style={styles.number}>
                <span style={styles.numberLabel}>Δ citas vs rival principal</span>
                {e.rival ? (
                  <>
                    <span style={{ ...styles.numberValue, color: toneColor(rivalTone) }}>
                      {rivalDelta ?? "—"}
                    </span>
                    <span style={styles.numberSub}>
                      {e.rival.domain} · 4 sem: {e.rival.rival_share_4w == null ? "—" : `${(e.rival.rival_share_4w * 100).toFixed(1)} %`} rival vs{" "}
                      {e.rival.own_share_4w == null ? "—" : `${(e.rival.own_share_4w * 100).toFixed(1)} %`} propio
                    </span>
                    <span style={styles.numberSub}>
                      citas 4 sem: {e.rival.own_citations_4w} propios · {e.rival.rival_citations_4w} rival
                    </span>
                  </>
                ) : (
                  <span style={{ ...styles.numberValue, opacity: 0.5 }}>sin rival</span>
                )}
              </div>
              <div style={styles.number}>
                <span style={styles.numberLabel}>Tendencia 4 semanas</span>
                <span
                  style={{
                    ...styles.numberValue,
                    color: trendLabel ? toneColor(trendTone) : theme.gray300,
                  }}
                >
                  {trendLabel ?? (low ? "—" : "sin datos")}
                </span>
                <span style={styles.numberSub}>
                  {low ? "muestra baja: sin flecha" : "presencia no marca, últimas 4 semanas"}
                </span>
              </div>
            </div>
          </section>
        );
      })}
    </>
  );
}

const styles: Record<string, React.CSSProperties> = {
  error: { margin: 0, color: theme.danger },
  loading: { margin: 0, opacity: 0.6, fontSize: 13 },
  card: {
    background: theme.white,
    border: `1px solid ${theme.gray300}`,
    borderRadius: theme.radius.md,
    padding: 16,
    display: "grid",
    gap: 12,
  },
  cardHead: { display: "flex", alignItems: "center", gap: 10, flexWrap: "wrap" },
  engine: { margin: 0, fontSize: theme.type.section, color: theme.green400, fontWeight: 600 },
  lowBadge: {
    fontSize: 10,
    fontWeight: 600,
    background: "#eee",
    color: "#666",
    padding: "2px 8px",
    borderRadius: 999,
  },
  numbers: {
    display: "grid",
    gridTemplateColumns: "repeat(auto-fit, minmax(200px, 1fr))",
    gap: 12,
  },
  number: {
    border: `1px solid ${theme.gray300}`,
    borderRadius: theme.radius.sm,
    background: theme.gray100,
    padding: "10px 12px",
    display: "grid",
    gap: 4,
    justifyItems: "start",
  },
  numberLabel: {
    fontSize: 11,
    textTransform: "uppercase",
    letterSpacing: 0.04,
    color: theme.green400,
    fontWeight: 700,
  },
  numberValue: { fontSize: 20, fontWeight: 600, lineHeight: 1.2 },
  numberSub: { fontSize: 11, opacity: 0.7 },
};
