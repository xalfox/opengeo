import { useEffect, useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { api, type RunInsight, type WhatChanged } from "../api/api";
import { theme } from "../theme";

type Props = {
  allowPartial?: boolean;
  enabled?: boolean;
};

const KEYS: Array<{ key: string; label: string }> = [
  { key: "brand_visibility_rate", label: "Visibilidad de marca" },
  { key: "mention_share_of_voice", label: "Cuota de voz (menciones)" },
  { key: "share_of_voice", label: "AEO citation SoV" },
  { key: "serp_citation_rate", label: "Brand citation in AIO" },
  { key: "classic_sov", label: "Classic SERP SoV" },
  { key: "llm_mention_rate", label: "LLM mentions" },
  { key: "gap_vs_rival_pp", label: "Gap vs rival" },
];

export function WhatChangedBlock({ allowPartial = false, enabled = true }: Props) {
  const [data, setData] = useState<WhatChanged | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!enabled) {
      setData(null);
      return;
    }
    let cancelled = false;
    setLoading(true);
    (async () => {
      try {
        const w = await api.whatChanged(allowPartial);
        if (!cancelled) setData(w);
      } catch (e) {
        if (!cancelled) setError(e instanceof Error ? e.message : "Error");
      } finally {
        if (!cancelled) setLoading(false);
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [allowPartial, enabled]);

  const insightByKey = useMemo(() => {
    const map = new Map<string, RunInsight>();
    for (const ins of data?.insights || []) {
      if (ins?.metric_key) map.set(ins.metric_key, ins);
    }
    return map;
  }, [data?.insights]);

  if (!enabled) return null;
  if (loading && !data) {
    return (
      <section style={styles.wrap}>
        <h3 style={styles.h3}>Qué cambió y qué hacer</h3>
        <p style={styles.muted}>Cargando comparación…</p>
      </section>
    );
  }
  if (error) return null;
  if (!data?.available || !data.compare) {
    return (
      <section style={styles.wrap}>
        <h3 style={styles.h3}>Qué cambió</h3>
        <p style={styles.muted}>Sin corrida ok anterior comparable todavía.</p>
      </section>
    );
  }

  const cmp = data.compare;
  // R6-R7: show LFL deltas whenever present; only blank when truly incomparable
  // AND no intersection deltas were produced.
  const show =
    cmp.confidence !== "incomparable" ||
    (cmp.deltas != null && Object.values(cmp.deltas).some((v) => typeof v === "number"));
  const insights = data.insights || [];
  const nShared =
    (cmp as { n_shared?: number; like_for_like?: { n_shared?: number; shared?: number } })
      .n_shared ??
    (cmp as { like_for_like?: { n_shared?: number; shared?: number } }).like_for_like
      ?.n_shared ??
    (cmp as { like_for_like?: { shared?: number } }).like_for_like?.shared;
  const deltas = KEYS.map((k) => ({
    ...k,
    delta: show ? cmp.deltas?.[k.key] : null,
    insight: insightByKey.get(k.key),
  }))
    // Hide binary presence flips that would render as ±100 pp.
    .filter(
      (x) =>
        typeof x.delta === "number" &&
        (x.key === "gap_vs_rival_pp" || Math.abs(x.delta as number) < 0.995),
    )
    .sort((a, b) => Math.abs(b.delta as number) - Math.abs(a.delta as number))
    .slice(0, 5);

  const hasInsights = insights.length > 0;

  return (
    <section style={styles.wrap}>
      <h3 style={styles.h3}>Qué cambió y qué hacer</h3>
      <p style={styles.meta}>
        {data.previous_run_id} → {data.current_run_id} · confianza {cmp.confidence ?? "—"}
        {typeof nShared === "number" ? ` · n compartido ${nShared}` : ""}
        {(cmp as { composition?: string }).composition === "lfl" ? " · LFL" : ""}
      </p>
      {!show && <p style={styles.warn}>Deltas ocultos: sets no comparables.</p>}
      {show && (cmp as { universe_mismatch?: boolean }).universe_mismatch && (
        <p style={styles.warn}>
          Universos ±15% distintos — deltas LFL sobre la intersección de prompts
          {typeof nShared === "number" ? ` (n=${nShared})` : ""}.
        </p>
      )}
      <ul style={styles.list}>
        {deltas.map((d) => {
          // gap_vs_rival_pp deltas are already in pp; rate deltas are fractions.
          const raw = d.delta as number;
          const v = d.key === "gap_vs_rival_pp" ? raw : raw * 100;
          const arrow = v > 0 ? "▲" : v < 0 ? "▼" : "—";
          const insight = d.insight;
          return (
            <li key={d.key} style={styles.item}>
              <div style={styles.itemHead}>
                <strong>
                  {arrow} {d.label}
                </strong>
                <span>
                  {v > 0 ? "+" : ""}
                  {v.toFixed(1)} pp
                </span>
              </div>
              {insight?.conclusion && <p style={styles.conclusion}>{insight.conclusion}</p>}
              {!!insight?.actionables?.length && (
                <ul style={styles.actions}>
                  {insight.actionables.map((a) => (
                    <li key={a.id || a.title} style={styles.action}>
                      {a.href ? (
                        <Link to={a.href} style={styles.link}>
                          {a.title}
                        </Link>
                      ) : (
                        <span style={styles.actionTitle}>{a.title}</span>
                      )}
                      {a.detail && <span style={styles.actionDetail}>{a.detail}</span>}
                    </li>
                  ))}
                </ul>
              )}
            </li>
          );
        })}
        {!deltas.length && <li style={styles.muted}>Sin movimientos relevantes en LFL.</li>}
      </ul>
      {!hasInsights && (
        <p style={styles.hint}>
          Revisa gaps &lt;30%, evidencia en Detalle y reintenta faltantes en Ejecuciones si la
          cobertura es baja.
        </p>
      )}
    </section>
  );
}

const styles: Record<string, React.CSSProperties> = {
  wrap: {
    background: theme.white,
    border: `1px solid ${theme.gray300}`,
    borderRadius: 12,
    padding: 16,
    display: "grid",
    gap: 8,
  },
  h3: { margin: 0, fontSize: 15, color: theme.green400 },
  meta: { margin: 0, fontSize: 12, opacity: 0.7 },
  muted: { margin: 0, fontSize: 12, opacity: 0.6 },
  warn: { margin: 0, fontSize: 12, color: "#b00020" },
  list: { margin: 0, padding: 0, listStyle: "none", display: "grid", gap: 10 },
  item: {
    display: "grid",
    gap: 6,
    fontSize: 13,
    padding: "10px 10px",
    background: theme.gray100,
    borderRadius: 8,
  },
  itemHead: {
    display: "flex",
    justifyContent: "space-between",
    gap: 12,
  },
  conclusion: { margin: 0, fontSize: 12, lineHeight: 1.4, opacity: 0.85 },
  actions: { margin: 0, padding: "0 0 0 14px", display: "grid", gap: 4 },
  action: { fontSize: 12, lineHeight: 1.35 },
  actionTitle: { fontWeight: 600 },
  actionDetail: { display: "block", opacity: 0.7, marginTop: 2 },
  link: { color: theme.green400, fontWeight: 600, textDecoration: "none" },
  hint: { margin: 0, fontSize: 11, opacity: 0.65 },
};
