import { theme } from "../theme";
import type { KpiCompare, Kpis } from "../api/api";
import { InfoTip } from "./InfoTip";
import { Sparkline } from "./Sparkline";

/** Weekly series keyed by KPI id (oldest → newest). */
export type KpiSparkSeries = Partial<Record<string, number[]>>;

type Props = {
  kpis: Kpis | null;
  scopeLabel: string;
  compareData?: KpiCompare | null;
  loading?: boolean;
  sparkSeries?: KpiSparkSeries | null;
  /** Hide gap vs rival (executive own-metrics mode). */
  ownOnly?: boolean;
};

function pct(n: number | undefined) {
  return `${((n ?? 0) * 100).toFixed(1)}%`;
}

/** Format gap already expressed in percentage points (API contract R3). */
function ppAlready(n: number | undefined | null) {
  if (n == null || Number.isNaN(n)) return "—";
  const sign = n > 0 ? "+" : "";
  return `${sign}${n.toFixed(1)} pp`;
}

function deltaPillText(delta: number, alreadyPp = false) {
  const v = alreadyPp ? delta : delta * 100;
  const arrow = v > 0 ? "▲" : v < 0 ? "▼" : "—";
  const pts = Math.abs(v).toFixed(1);
  return `${arrow} ${pts} pp`;
}

function engineLabel(engine: string) {
  if (engine === "google_aio") return "Google AIO";
  if (engine === "chatgpt" || engine === "chat_gpt") return "ChatGPT";
  if (engine === "perplexity") return "Perplexity";
  if (engine === "gemini") return "Gemini";
  return engine;
}

type Card = {
  label: string;
  value: string;
  hint: string;
  key: string;
  big?: boolean;
  secondary?: boolean;
};

export function KpiBar({ kpis, scopeLabel, compareData, loading, sparkSeries, ownOnly }: Props) {
  if (loading && !kpis) {
    return (
      <section style={styles.wrap}>
        <div style={styles.skeletonRow}>
          <div style={styles.skeleton} />
          <div style={styles.skeleton} />
          <div style={styles.skeleton} />
        </div>
        <p style={styles.empty}>Cargando datos…</p>
      </section>
    );
  }

  if (!kpis || (!kpis.week && !kpis.month && !kpis.run_id)) {
    return (
      <section style={styles.wrap}>
        <p style={styles.empty}>Sin datos de KPIs todavía.</p>
      </section>
    );
  }

  const t = kpis.totals;
  const ps = kpis.prompt_set;
  const llmHintSuffix =
    kpis.llm_run_id && kpis.llm_run_id !== kpis.run_id ? ` · ${kpis.llm_run_id}` : "";
  const lfl = compareData?.like_for_like;
  const showDeltas =
    !!compareData &&
    compareData.compatible !== false &&
    compareData.confidence !== "incomparable";

  const primary: Card[] = [
    {
      label: "Visibilidad de marca",
      value: pct(t.brand_visibility_rate),
      hint: "General · mención o cita / observaciones",
      key: "brand_visibility_rate",
      big: true,
    },
    {
      label: "Cuota de voz (menciones)",
      value: pct(t.mention_share_of_voice),
      hint: "menciones propias vs competidores",
      key: "mention_share_of_voice",
    },
    {
      label: "AEO citation SoV",
      value: pct(t.share_of_voice),
      hint:
        t.citation_universe
          ? `${t.citation_own ?? 0}/${t.citation_universe} citas · base: citas observadas`
          : "citaciones de la marca en respuestas",
      key: "share_of_voice",
    },
  ];
  if (!ownOnly && t.rival_domain && t.gap_vs_rival_pp != null) {
    primary.push({
      label: "Gap vs rival",
      value: ppAlready(t.gap_vs_rival_pp),
      hint: (() => {
        const rival = `${t.rival_domain}${t.rival_share != null ? ` (${pct(t.rival_share)})` : ""}`;
        return `Marca − ${rival}${kpis.week ? ` · ${kpis.week}` : ""}${
          t.serp_prompts ? ` · ${t.serp_prompts} SERP` : ""
        }. Solo rivales tracked. Excluye YouTube/Reddit/medios.`;
      })(),
      key: "gap_vs_rival_pp",
    });
  }

  const secondary: Card[] = [
    {
      label: "Classic SERP SoV",
      value: pct(t.classic_sov),
      hint: "real estate orgánico ponderado",
      key: "classic_sov",
      secondary: true,
    },
    {
      label: "AIO availability",
      value: pct(t.aio_present_rate),
      hint: `${t.aio_present}/${t.serp_prompts} prompts · Google mostró AIO`,
      key: "aio_present_rate",
      secondary: true,
    },
    {
      label: "Brand citation in AIO",
      value: pct(t.serp_citation_rate),
      hint: `${t.serp_cited}/${t.serp_prompts} citaciones de la marca en AIO`,
      key: "serp_citation_rate",
      secondary: true,
    },
    {
      label: "LLM mentions",
      value: pct(t.llm_mention_rate),
      hint: `${t.llm_mentioned}/${t.llm_responses} · última respuesta por prompt y motor${llmHintSuffix}`,
      key: "llm_mention_rate",
      secondary: true,
    },
    {
      label: "LLM citations",
      value: pct(t.llm_citation_rate),
      hint: `${t.llm_cited}/${t.llm_responses} con fuente · última por prompt y motor · casi solo Perplexity${llmHintSuffix}`,
      key: "llm_citation_rate",
      secondary: true,
    },
  ];

  const setBadge = ps
    ? `SERP ${ps.serp_observed} · LLM ${ps.llm_observed} prompts · 1 observación por prompt y motor · catálogo ${ps.active_catalog} (diagnóstico)`
    : null;

  const lflBadge = lfl
    ? `LFL · ${lfl.serp_shared} SERP compartidos · +${lfl.only_in_b} / −${lfl.only_in_a}`
    : null;

  const confidenceBadge = compareData?.confidence
    ? `Confianza: ${compareData.confidence}`
    : null;

  function renderCard(c: Card) {
    const delta = compareData?.deltas?.[c.key];
    const showDelta = showDeltas && typeof delta === "number";
    const spark = sparkSeries?.[c.key];
    const sparkStroke = c.big ? theme.lime300 : theme.green400;
    return (
      <article
        key={c.label}
        style={{
          ...styles.card,
          ...(c.big ? styles.cardBig : {}),
          ...(c.secondary ? styles.cardSecondary : {}),
        }}
      >
        <p style={styles.label}>
          <span style={styles.labelText}>{c.label}</span>
          <InfoTip
            metricId={c.key}
            base={[
              c.hint,
              kpis?.week ? `semana ${kpis.week}` : null,
              t?.serp_prompts != null ? `n ${t.serp_prompts}` : null,
              t?.citation_universe != null ? `universo ${t.citation_universe}` : null,
            ]
              .filter(Boolean)
              .join(" · ")}
          />
        </p>
        <p style={{ ...styles.value, ...(c.big ? styles.valueBig : {}), ...(c.secondary ? styles.valueSecondary : {}) }}>
          {c.value}
        </p>
        {spark && spark.length >= 2 && (
          <div style={styles.sparkWrap}>
            <Sparkline
              values={spark}
              stroke={sparkStroke}
              fill={c.big ? theme.lime300 : theme.green400}
              title={`Tendencia · ${c.label}`}
            />
          </div>
        )}
        {showDelta && typeof delta === "number" && (
          <span
            style={{
              ...styles.delta,
              ...(delta > 0 ? styles.deltaUp : delta < 0 ? styles.deltaDown : styles.deltaFlat),
              ...(c.big ? styles.deltaOnDark : null),
            }}
          >
            {deltaPillText(delta)}
          </span>
        )}
        <p style={styles.hint}>{c.hint}</p>
      </article>
    );
  }

  return (
    <section style={{ ...styles.wrap, ...(loading ? styles.loadingDim : {}) }}>
      <div style={styles.head}>
        <h2 style={styles.h2}>Indicadores globales</h2>
        <span style={styles.week}>{scopeLabel}{loading ? " · actualizando…" : ""}</span>
      </div>
      {(setBadge || lflBadge || confidenceBadge) && (
        <div style={styles.metaRow}>
          {setBadge && <span style={styles.metaBadge}>{setBadge}</span>}
          {lflBadge && <span style={styles.metaBadgeLfl}>{lflBadge}</span>}
          {confidenceBadge && (
            <span
              style={
                compareData?.confidence === "incomparable"
                  ? styles.metaBadgeDanger
                  : compareData?.confidence === "weak"
                    ? styles.metaBadgeWarn
                    : styles.metaBadgeLfl
              }
            >
              {confidenceBadge}
            </span>
          )}
        </div>
      )}
      <div style={styles.grid}>{primary.map(renderCard)}</div>
      <p style={styles.sectionLabel}>Rates y Classic SoV (diagnóstico)</p>
      <div style={styles.grid}>{secondary.map(renderCard)}</div>
      {kpis.engines.length > 0 && (
        <div style={styles.engines}>
          <p style={styles.sectionLabel}>Presencia por motor · base: todos los clusters</p>
          {kpis.engines.map((e) => (
            <span key={e.engine} style={styles.engineBadge} title={`Visibilidad en ${engineLabel(e.engine)}`}>
              <strong>{engineLabel(e.engine)}</strong> · {pct(e.presence_rate)}
              {typeof e.share_of_voice === "number" ? ` · cite SoV ${pct(e.share_of_voice)}` : ""}
            </span>
          ))}
        </div>
      )}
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
    gap: theme.space.md,
  },
  loadingDim: { opacity: 0.85 },
  skeletonRow: { display: "grid", gridTemplateColumns: "1fr 1fr 1fr", gap: 12 },
  skeleton: {
    height: 72,
    borderRadius: 10,
    background: `linear-gradient(90deg, ${theme.gray100} 25%, #eee 50%, ${theme.gray100} 75%)`,
    backgroundSize: "200% 100%",
  },
  head: { display: "flex", justifyContent: "space-between", alignItems: "baseline", gap: 12, flexWrap: "wrap" },
  h2: { margin: 0, fontSize: theme.type.section, fontWeight: 600, color: theme.green400 },
  week: { fontSize: theme.type.kicker, color: theme.black, opacity: 0.6 },
  metaRow: { display: "flex", flexWrap: "wrap" as const, gap: 8 },
  metaBadge: {
    fontSize: 11,
    background: theme.gray100,
    color: theme.black,
    padding: "4px 10px",
    borderRadius: 6,
    opacity: 0.85,
  },
  metaBadgeLfl: {
    fontSize: 11,
    background: theme.lime300,
    color: theme.green400,
    padding: "4px 10px",
    borderRadius: 6,
    fontWeight: 600,
  },
  metaBadgeWarn: {
    fontSize: 11,
    background: "#fff3cd",
    color: "#856404",
    padding: "4px 10px",
    borderRadius: 6,
    fontWeight: 600,
  },
  metaBadgeDanger: {
    fontSize: 11,
    background: "#fdecea",
    color: "#b00020",
    padding: "4px 10px",
    borderRadius: 6,
    fontWeight: 600,
  },
  sectionLabel: {
    margin: "4px 0 0",
    fontSize: 11,
    textTransform: "uppercase" as const,
    letterSpacing: "0.04em",
    opacity: 0.55,
  },
  grid: {
    display: "grid",
    gridTemplateColumns: "repeat(auto-fit, minmax(200px, 1fr))",
    gap: 12,
  },
  card: {
    background: theme.gray100,
    borderRadius: theme.radius.sm,
    padding: "14px 16px",
    display: "grid",
    gap: 4,
    alignContent: "start",
    minHeight: 108,
  },
  cardBig: { background: theme.green400, color: theme.white },
  cardSecondary: {
    background: theme.white,
    border: `1px solid ${theme.gray300}`,
  },
  label: {
    margin: 0,
    fontSize: 12,
    display: "flex",
    alignItems: "center",
    gap: 2,
    // Avoid opacity on this node — it would make InfoTip translucent (illegible over cards).
    color: "inherit",
  },
  labelText: {
    textTransform: "uppercase" as const,
    letterSpacing: "0.04em",
    fontSize: theme.type.kicker,
    fontWeight: 600,
    opacity: 0.75,
  },
  value: { margin: "4px 0 0", fontSize: theme.type.kpiValue, fontWeight: 600, fontVariantNumeric: "tabular-nums" },
  valueBig: { color: theme.lime300 },
  valueSecondary: { fontSize: theme.type.kpiValue },
  sparkWrap: { margin: "4px 0 2px" },
  delta: {
    justifySelf: "start",
    marginTop: 4,
    fontSize: 12,
    fontWeight: 600,
    borderRadius: 999,
    padding: "2px 8px",
    width: "fit-content",
  },
  deltaUp: { background: "#e5f6ee", color: theme.success },
  deltaDown: { background: "#fdecea", color: theme.danger },
  deltaFlat: { background: theme.gray100, color: theme.black },
  deltaOnDark: { background: "rgba(240,255,61,0.18)", color: theme.lime300 },
  hint: { margin: 0, fontSize: 12, opacity: 0.7 },
  engines: { display: "flex", flexWrap: "wrap" as const, gap: 8 },
  engineBadge: {
    fontSize: 12,
    background: theme.gray100,
    padding: "6px 10px",
    borderRadius: 999,
  },
  empty: { margin: 0, opacity: 0.6 },
};
