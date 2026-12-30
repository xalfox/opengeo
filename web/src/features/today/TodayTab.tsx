import { useCallback, useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { api, type LlmDenominator } from "../../shared/api/api";
import { formatPromptLabel } from "../../shared/prompts";
import { KpiBar } from "../../shared/ui/KpiBar";
import { Button } from "../../shared/ui/Button";
import { PageToolbar } from "../../shared/ui/PageToolbar";
import { theme } from "../../shared/theme";
import { WhatChangedCard, RivalStatusBadge } from "../../shared/WhatChanged";

type TodayDigest = {
  kpis?: Parameters<typeof KpiBar>[0]["kpis"];
  anomalies?: { type: string; message: string }[];
  what_changed?: import("../../shared/WhatChanged").WhatChangedPayload;
  top_gaps?: {
    cluster: string;
    engine: string;
    presence_rate: number;
    top_competitor?: string;
    top_competitor_status?: string | null;
  }[];
  opportunities?: {
    items: {
      opportunity_id: string;
      prompt_id: string;
      text?: string;
      engine: string;
      rival_domain?: string;
      impact_score?: number;
      status: string;
      notes?: string;
      opportunity_type?: string;
      title?: string;
      action?: string;
    }[];
    total: number;
  };
  prompt_movers?: {
    gains?: { prompt_id: string; delta?: number | null; text?: string; change_label?: string | null }[];
    drops?: { prompt_id: string; delta?: number | null; text?: string; change_label?: string | null }[];
  };
  last_run?: {
    run_id: string;
    status: string;
    error_summary?: string;
    origin?: string | null;
    cadence?: string | null;
  };
  competitor_kpis?: {
    gap_pp?: number;
    brand_share?: number;
    brand_share_delta?: number | null;
    top_rival?: { domain: string };
  };
  llm_denominator?: LlmDenominator | null;
};

function moverLabel(m: { delta?: number | null; change_label?: string | null }) {
  if (m.change_label) return m.change_label;
  if (typeof m.delta !== "number") return "";
  if (Math.abs(m.delta) >= 0.999) return m.delta > 0 ? "nuevo" : "sin datos";
  const pp = m.delta * 100;
  return `(${pp > 0 ? "+" : ""}${pp.toFixed(1)}pp)`;
}

const TYPE_SHORT: Record<string, string> = {
  gap_visibilidad: "Gap",
  mejorar_contenido: "Contenido",
  pr_lb_medios: "PR/LB",
  replicar_estrategia: "Replicar",
  recuperar_caida: "Caída",
  format_signal: "Formato",
};

export function TodayTab() {
  const [data, setData] = useState<TodayDigest | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);

  const load = useCallback(async () => {
    try {
      setLoading(true);
      setError(null);
      const d = (await api.today()) as TodayDigest;
      setData(d);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Error cargando Hoy");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  if (loading && !data) {
    return <p style={{ opacity: 0.6 }}>Cargando panel Hoy…</p>;
  }

  const opps = data?.opportunities?.items ?? [];
  const gains = data?.prompt_movers?.gains ?? [];
  const drops = data?.prompt_movers?.drops ?? [];

  return (
    <div style={styles.wrap}>
      {error && <p style={styles.error}>{error}</p>}
      <PageToolbar>
        <Button onClick={() => void load()}>Recargar</Button>
      </PageToolbar>
      <section style={styles.card}>
        {(data?.anomalies?.length ?? 0) > 0 && (
          <ul style={styles.anomalyList}>
            {data!.anomalies!.map((a) => (
              <li key={`${a.type}-${a.message}`}>{a.message}</li>
            ))}
          </ul>
        )}
        {data?.last_run && (
          <p style={styles.meta}>
            Corrida de KPIs: <strong>{data.last_run.run_id}</strong> · {data.last_run.status}
            {data.kpis?.week ? ` · semana ${data.kpis.week}` : ""}
            {data.last_run.origin ? ` · origen ${data.last_run.origin}` : ""}
            {data.last_run.error_summary ? ` · ${data.last_run.error_summary}` : ""}
          </p>
        )}
        {data?.kpis?.totals && (
          <p style={styles.meta}>
            {data.kpis.totals.rival_domain != null &&
            data.kpis.totals.gap_vs_rival_pp != null ? (
              <>
                Gap de cuota vs rival:{" "}
                {(data.kpis.totals.gap_vs_rival_pp > 0 ? "+" : "") +
                  data.kpis.totals.gap_vs_rival_pp.toFixed(1)}{" "}
                pp
                {data.kpis.week ? ` · ${data.kpis.week}` : ""}
                {data.kpis.totals.serp_prompts
                  ? ` · ${data.kpis.totals.serp_prompts} SERP`
                  : ""}
                . Cuota de citas, no presencia por cluster.
                {data.competitor_kpis?.top_rival
                  ? ` Rival: ${data.competitor_kpis.top_rival.domain}.`
                  : ""}
              </>
            ) : (
              <>Sin rival tracked con citas esta semana — gap oculto.</>
            )}
          </p>
        )}
      </section>

      {data?.llm_denominator?.ratio_label ? (
        <p style={styles.meta}>
          Cobertura LLM {data.llm_denominator.ratio_label} elegibles (chat|both)
          {data.llm_denominator.week ? ` · ${data.llm_denominator.week}` : ""}. Catálogo activo{" "}
          {data.llm_denominator.catalog} es diagnóstico.
        </p>
      ) : null}

      <KpiBar
        kpis={data?.kpis ?? null}
        scopeLabel={data?.kpis?.week ? `Hoy · ${data.kpis.week}` : "Hoy · semana cerrada"}
        loading={loading}
      />

      <div style={styles.grid}>
        <section style={styles.card}>
          <h3 style={styles.h3}>Prompt movers</h3>
          <p style={styles.sub}>Ganancias</p>
          <ul style={styles.list}>
            {gains.slice(0, 5).map((m) => (
              <li key={`g-${m.prompt_id}`} title={m.prompt_id}>
                ▲ {formatPromptLabel(m)} {moverLabel(m)}
              </li>
            ))}
            {!gains.length && <li style={{ opacity: 0.6 }}>Sin ganancias</li>}
          </ul>
          <p style={styles.sub}>Pérdidas</p>
          <ul style={styles.list}>
            {drops.slice(0, 5).map((m) => (
              <li key={`d-${m.prompt_id}`} title={m.prompt_id}>
                ▼ {formatPromptLabel(m)} {moverLabel(m)}
              </li>
            ))}
            {!drops.length && <li style={{ opacity: 0.6 }}>Sin pérdidas</li>}
          </ul>
        </section>

        <section style={styles.card}>
          <h3 style={styles.h3}>Top gaps</h3>
          <ul style={styles.list}>
            {(data?.top_gaps ?? []).map((g) => (
              <li key={`${g.cluster}-${g.engine}`}>
                {g.cluster} / {g.engine}: {(g.presence_rate * 100).toFixed(1)}%
                {g.top_competitor ? (
                  <>
                    {" · vs "}
                    {g.top_competitor}
                    <RivalStatusBadge status={g.top_competitor_status} />
                  </>
                ) : (
                  ""
                )}
              </li>
            ))}
            {!data?.top_gaps?.length && <li style={{ opacity: 0.6 }}>Sin gaps</li>}
          </ul>
        </section>

        <WhatChangedCard what={data?.what_changed} />

        <section style={styles.card}>
          <div style={styles.oppHead}>
            <h3 style={styles.h3}>
              Oportunidades <span style={styles.chip}>{data?.opportunities?.total ?? 0}</span>
            </h3>
            <Link to="/opportunities" style={styles.link}>
              Ver todas →
            </Link>
          </div>
          <ul style={styles.list}>
            {opps.map((o) => (
              <li key={o.opportunity_id} title={o.action || o.prompt_id}>
                {o.opportunity_type && (
                  <span style={styles.typeTag}>{TYPE_SHORT[o.opportunity_type] || o.opportunity_type}</span>
                )}{" "}
                <strong>{o.title || formatPromptLabel(o)}</strong> · {o.engine}
                {o.rival_domain ? ` · vs ${o.rival_domain}` : ""}
                {typeof o.impact_score === "number" ? ` · impacto ${o.impact_score.toFixed(2)}` : ""}
              </li>
            ))}
            {!opps.length && (
              <li style={{ opacity: 0.6 }}>
                Sin oportunidades abiertas. Genéralas tras un run, desde Gaps o en{" "}
                <Link to="/opportunities">Oportunidades</Link>.
              </li>
            )}
          </ul>
        </section>
      </div>
    </div>
  );
}

const styles: Record<string, React.CSSProperties> = {
  wrap: { display: "grid", gap: 16 },
  card: {
    background: theme.white,
    border: `1px solid ${theme.gray300}`,
    borderRadius: 12,
    padding: 16,
  },
  head: { display: "flex", justifyContent: "space-between", alignItems: "center", gap: 12 },
  h2: { margin: 0, color: theme.green400, fontSize: 18 },
  h3: { margin: "0 0 8px", color: theme.green400, fontSize: 15 },
  oppHead: { display: "flex", justifyContent: "space-between", alignItems: "baseline", gap: 8 },
  link: { fontSize: 12, color: theme.green400, textDecoration: "none", fontWeight: 600 },
  typeTag: {
    display: "inline-block",
    fontSize: 10,
    fontWeight: 600,
    background: theme.gray100,
    borderRadius: 4,
    padding: "1px 6px",
    marginRight: 4,
  },
  hint: { margin: "6px 0 0", fontSize: 13, opacity: 0.7 },
  meta: { margin: "8px 0 0", fontSize: 13 },
  anomalyList: {
    margin: "10px 0 0",
    padding: "10px 12px 10px 28px",
    background: "#fff3cd",
    borderRadius: 8,
    fontSize: 13,
  },
  grid: {
    display: "grid",
    gridTemplateColumns: "repeat(auto-fit, minmax(260px, 1fr))",
    gap: 12,
  },
  list: { margin: 0, paddingLeft: 18, fontSize: 13, lineHeight: 1.6 },
  sub: { margin: "8px 0 4px", fontSize: 11, textTransform: "uppercase", opacity: 0.55 },
  chip: {
    fontSize: 12,
    background: theme.lime300,
    padding: "2px 8px",
    borderRadius: 999,
    marginLeft: 6,
  },
  btn: {
    border: `1px solid ${theme.green400}`,
    background: theme.white,
    color: theme.green400,
    borderRadius: 8,
    padding: "6px 12px",
    cursor: "pointer",
    fontFamily: theme.font,
  },
  error: { color: "#b00020", margin: 0 },
};
