import { Link } from "react-router-dom";
import type { LiveAnalysis, PromptDetail, SourceRef } from "../../shared/api/api";
import { formatClusterLabel, UNCLUSTERED_ID } from "../../shared/clusters";
import { BRAND_DOMAIN, BRAND_NAME, BRAND_NEEDLES } from "../../shared/brand";
import { theme } from "../../shared/theme";

const TYPE_LABEL: Record<string, string> = {
  gap_visibilidad: "Gap de visibilidad",
  mejorar_contenido: "Mejorar contenido",
  cubrir_gap_rival: "Cubrir gap de rival",
  dominio_emergente: "Dominio emergente",
  pr_lb_medios: "PR / LB medios",
  replicar_estrategia: "Replicar estrategia",
  recuperar_caida: "Recuperar caída",
  format_signal: "Señal de formato",
};

function highlightNeedles() {
  return BRAND_NEEDLES;
}

function Highlight({ text }: { text: string }) {
  const needles = highlightNeedles();
  const pattern = needles.map((t) => t.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")).join("|");
  const re = new RegExp(`(${pattern})`, "gi");
  const parts = text.split(re);
  return (
    <>
      {parts.map((p, i) =>
        p ? (
          i % 2 === 1 ? (
            <mark key={i} style={{ background: theme.lime300, padding: "0 2px" }}>
              {p}
            </mark>
          ) : (
            <span key={i}>{p}</span>
          )
        ) : null,
      )}
    </>
  );
}

function isBrandRef(ref: SourceRef): boolean {
  const hay = `${ref.domain ?? ""} ${ref.url ?? ""}`.toLowerCase();
  return hay.includes(BRAND_DOMAIN) || hay.includes(BRAND_NAME.toLowerCase());
}

function PresenceBanner({
  presence,
}: {
  presence: LiveAnalysis["presence"] | null;
}) {
  if (!presence) return null;
  const copy =
    presence === "present"
      ? {
          title: `${BRAND_NAME} aparece`,
          detail: "La marca está presente en las respuestas analizadas. Revisa cómo reforzar citabilidad y cobertura.",
          bg: "#E8F5EF",
          border: theme.success,
          color: theme.success,
        }
      : presence === "partial"
        ? {
            title: "Presencia parcial",
            detail: `${BRAND_NAME} aparece en algunos motores y falta en otros. Prioriza cerrar los huecos.`,
            bg: theme.warn,
            border: theme.warnText,
            color: theme.warnText,
          }
        : {
            title: `${BRAND_NAME} no aparece`,
            detail: `Ninguna respuesta de este test menciona o cita a ${BRAND_NAME}. Abajo: diagnóstico y plan de acción.`,
            bg: theme.warn,
            border: theme.warnText,
            color: theme.warnText,
          };
  return (
    <div
      style={{
        ...styles.banner,
        background: copy.bg,
        borderColor: copy.border,
      }}
    >
      <div style={{ ...styles.bannerTitle, color: copy.color }}>{copy.title}</div>
      <p style={styles.bannerDetail}>{copy.detail}</p>
    </div>
  );
}

function EngineChip({
  label,
  mentioned,
  cited,
  extra,
}: {
  label: string;
  mentioned?: boolean;
  cited?: boolean;
  extra?: string;
}) {
  const ok = Boolean(mentioned || cited);
  return (
    <span
      style={{
        ...styles.chip,
        background: ok ? theme.lime300 : theme.white,
        borderColor: ok ? theme.green400 : theme.gray300,
      }}
      title={extra}
    >
      <strong>{label}</strong>
      <span style={styles.chipMeta}>
        {mentioned != null && <>mention {mentioned ? "sí" : "no"}</>}
        {mentioned != null && cited != null && " · "}
        {cited != null && <>cite {cited ? "sí" : "no"}</>}
        {extra ? ` · ${extra}` : null}
      </span>
    </span>
  );
}

function SourceList({ refs, limit = 12 }: { refs: SourceRef[]; limit?: number }) {
  if (!refs.length) return null;
  return (
    <ul style={styles.list}>
      {refs.slice(0, limit).map((r, i) => {
        const label = r.title || r.domain || r.url || "—";
        const brandHit = isBrandRef(r);
        return (
          <li key={i} style={brandHit ? styles.listBrand : undefined}>
            {r.url ? (
              <a href={r.url} target="_blank" rel="noreferrer">
                {label}
              </a>
            ) : (
              label
            )}
            {r.domain ? <span style={styles.domainTag}>{r.domain}</span> : null}
          </li>
        );
      })}
    </ul>
  );
}

export function LiveResults({
  detail,
  analysis,
}: {
  detail: PromptDetail;
  analysis?: LiveAnalysis | null;
}) {
  const presence = analysis?.presence ?? null;
  const diagnosis = analysis?.diagnosis ?? [];
  const opportunities = analysis?.opportunities ?? [];
  const runId = detail.run_id ?? analysis?.opportunities?.[0]?.source_run_id ?? null;

  return (
    <section style={styles.results}>
      <div style={styles.resultsHead}>
        <h3 style={styles.resultsTitle}>Resultados en vivo</h3>
        <p style={styles.meta} title={detail.prompt.prompt_id}>
          {detail.prompt.prompt_id} ·{" "}
          {formatClusterLabel(detail.prompt.cluster, detail.prompt.cluster_label) ||
            detail.prompt.cluster ||
            UNCLUSTERED_ID}{" "}
          · run {runId ?? "—"}
        </p>
      </div>
      <p style={styles.promptText}>{detail.prompt.text}</p>

      <PresenceBanner presence={presence} />

      <div style={styles.chipRow}>
        {detail.serp && (
          <EngineChip
            label="Google AIO"
            cited={Boolean(detail.serp.brand_cited)}
            mentioned={Boolean(detail.serp.brand_cited)}
            extra={
              detail.serp.aio_present
                ? `AIO sí · rank ${detail.serp.aio_rank_absolute ?? "—"}`
                : "AIO no"
            }
          />
        )}
        {detail.llm.map((r) => (
          <EngineChip
            key={r.engine}
            label={r.engine}
            mentioned={Boolean(r.brand_mentioned)}
            cited={Boolean(r.brand_cited)}
            extra={r.mention_signal && r.mention_signal !== "none" ? r.mention_signal : undefined}
          />
        ))}
      </div>

      <div style={styles.resultGrid}>
        <article style={styles.resultCard}>
          <h4 style={styles.cardH}>Google AIO (SERP)</h4>
          {detail.serp ? (
            <>
              {detail.serp.aio_text && (
                <div style={styles.block}>
                  <div style={styles.blockLabel}>Respuesta AIO</div>
                  <div style={styles.blockBody}>
                    <Highlight text={detail.serp.aio_text.slice(0, 4000)} />
                  </div>
                </div>
              )}
              {detail.serp.references.length > 0 && (
                <div style={styles.block}>
                  <div style={styles.blockLabel}>Referencias ({detail.serp.references.length})</div>
                  <SourceList refs={detail.serp.references} />
                </div>
              )}
            </>
          ) : (
            <p style={styles.muted}>Sin fila SERP en este run (tipo chat-only o error).</p>
          )}
        </article>

        <article style={styles.resultCard}>
          <h4 style={styles.cardH}>LLM</h4>
          {detail.llm.length ? (
            detail.llm.map((r) => (
              <div key={r.engine} style={styles.llmBlock}>
                <div style={styles.llmHead}>
                  <strong>{r.engine}</strong>
                  <span style={styles.muted}>
                    mention {r.brand_mentioned ? "sí" : "no"} · cite {r.brand_cited ? "sí" : "no"}
                  </span>
                </div>
                {r.response_text && (
                  <div style={styles.blockBody}>
                    <Highlight text={r.response_text.slice(0, 3000)} />
                  </div>
                )}
                {r.sources.length > 0 && <SourceList refs={r.sources} limit={8} />}
              </div>
            ))
          ) : (
            <p style={styles.muted}>Sin respuestas LLM en este run.</p>
          )}
        </article>
      </div>

      {(diagnosis.length > 0 || analysis) && (
        <article style={styles.diagCard}>
          <div style={styles.diagHead}>
            <h4 style={styles.cardH}>
              {presence === "present" ? "Cómo mejorar la presencia" : "Diagnóstico AEO"}
            </h4>
            {!analysis && <span style={styles.muted}>Generando análisis…</span>}
          </div>
          {diagnosis.length > 0 ? (
            <ul style={styles.diagList}>
              {diagnosis.map((b, i) => (
                <li key={i}>{b}</li>
              ))}
            </ul>
          ) : analysis?.error ? (
            <p style={styles.muted}>No se pudo generar el diagnóstico para este test.</p>
          ) : (
            <p style={styles.muted}>Sin bullets de diagnóstico todavía.</p>
          )}
        </article>
      )}

      <article style={styles.recsCard}>
        <div style={styles.diagHead}>
          <h4 style={styles.cardH}>Recomendaciones</h4>
          {runId && (
            <Link
              to={`/opportunities?source_run_id=${encodeURIComponent(runId)}`}
              style={styles.linkCta}
            >
              Ver en Oportunidades
            </Link>
          )}
        </div>
        {opportunities.length === 0 ? (
          <p style={styles.muted}>
            {analysis
              ? "No se crearon oportunidades tipadas para este resultado."
              : "Las recomendaciones aparecerán al completar el análisis."}
          </p>
        ) : (
          <div style={styles.recGrid}>
            {opportunities.map((o) => (
              <div key={o.opportunity_id} style={styles.recItem}>
                <div style={styles.recTop}>
                  <span style={styles.typeBadge}>
                    {TYPE_LABEL[o.opportunity_type || ""] || o.opportunity_type || "Acción"}
                  </span>
                  <span style={styles.muted}>{o.engine}</span>
                </div>
                <div style={styles.recTitle}>{o.title || "Sin título"}</div>
                {o.action && <p style={styles.recAction}>{o.action}</p>}
                {o.rival_domain && (
                  <p style={styles.muted}>Rival: {o.rival_domain}</p>
                )}
              </div>
            ))}
          </div>
        )}
      </article>
    </section>
  );
}

const styles: Record<string, React.CSSProperties> = {
  results: {
    borderTop: `1px solid ${theme.gray300}`,
    paddingTop: 16,
    display: "grid",
    gap: 14,
  },
  resultsHead: { display: "grid", gap: 4 },
  resultsTitle: { margin: 0, color: theme.green400, fontSize: 18 },
  meta: { margin: 0, fontSize: 12, opacity: 0.7 },
  promptText: { margin: 0, fontSize: 15, fontWeight: 600, lineHeight: 1.4 },
  banner: {
    border: "1px solid",
    borderRadius: 12,
    padding: "14px 16px",
    display: "grid",
    gap: 4,
  },
  bannerTitle: { fontSize: 16, fontWeight: 700 },
  bannerDetail: { margin: 0, fontSize: 13, lineHeight: 1.45, opacity: 0.9 },
  chipRow: { display: "flex", flexWrap: "wrap", gap: 8 },
  chip: {
    display: "inline-flex",
    flexDirection: "column",
    gap: 2,
    border: "1px solid",
    borderRadius: 10,
    padding: "8px 10px",
    fontSize: 12,
    minWidth: 120,
  },
  chipMeta: { opacity: 0.75, fontWeight: 500 },
  resultGrid: {
    display: "grid",
    gridTemplateColumns: "repeat(auto-fit, minmax(280px, 1fr))",
    gap: 12,
  },
  resultCard: {
    background: theme.gray100,
    borderRadius: 12,
    padding: 14,
    display: "grid",
    gap: 10,
    border: `1px solid ${theme.gray300}`,
  },
  cardH: { margin: 0, fontSize: 14, color: theme.green400 },
  block: { display: "grid", gap: 6 },
  blockLabel: {
    fontSize: 11,
    fontWeight: 700,
    textTransform: "uppercase",
    opacity: 0.65,
  },
  blockBody: {
    fontSize: 13,
    lineHeight: 1.45,
    maxHeight: 280,
    overflowY: "auto",
    whiteSpace: "pre-wrap",
  },
  llmBlock: {
    display: "grid",
    gap: 8,
    paddingTop: 8,
    borderTop: `1px solid ${theme.gray300}`,
  },
  llmHead: {
    display: "flex",
    justifyContent: "space-between",
    gap: 8,
    fontSize: 13,
  },
  list: { margin: 0, paddingLeft: 18, fontSize: 12, display: "grid", gap: 6 },
  listBrand: {
    background: "rgba(240, 255, 61, 0.35)",
    borderRadius: 6,
    padding: "2px 6px",
    marginLeft: -6,
  },
  domainTag: {
    marginLeft: 6,
    fontSize: 11,
    opacity: 0.65,
  },
  diagCard: {
    background: theme.white,
    border: `1px solid ${theme.gray300}`,
    borderRadius: 12,
    padding: 14,
    display: "grid",
    gap: 10,
  },
  diagHead: {
    display: "flex",
    justifyContent: "space-between",
    alignItems: "center",
    gap: 12,
  },
  diagList: {
    margin: 0,
    paddingLeft: 18,
    fontSize: 13,
    lineHeight: 1.5,
    display: "grid",
    gap: 6,
  },
  recsCard: {
    background: theme.gray100,
    border: `1px solid ${theme.gray300}`,
    borderRadius: 12,
    padding: 14,
    display: "grid",
    gap: 12,
  },
  linkCta: {
    color: theme.green400,
    fontWeight: 700,
    fontSize: 13,
    textDecoration: "none",
  },
  recGrid: {
    display: "grid",
    gridTemplateColumns: "repeat(auto-fit, minmax(240px, 1fr))",
    gap: 10,
  },
  recItem: {
    background: theme.white,
    borderRadius: 10,
    padding: 12,
    display: "grid",
    gap: 6,
    border: `1px solid ${theme.gray300}`,
  },
  recTop: {
    display: "flex",
    justifyContent: "space-between",
    gap: 8,
    alignItems: "center",
  },
  typeBadge: {
    background: theme.lime300,
    color: theme.black,
    fontSize: 11,
    fontWeight: 700,
    borderRadius: 999,
    padding: "2px 8px",
  },
  recTitle: { fontSize: 13, fontWeight: 700, lineHeight: 1.35 },
  recAction: { margin: 0, fontSize: 12, lineHeight: 1.45, opacity: 0.85 },
  muted: { opacity: 0.7, fontSize: 12, margin: 0 },
};
