import { useCallback, useEffect, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { api, getActiveMarket, type ExecutiveReport, type KpiCompare } from "../../shared/api/api";
import {
  WhatChangedCard,
  type WhatChangedPayload,
} from "../../shared/WhatChanged";
import { downloadBlob } from "../../shared/lib/download";
import { formatPromptLabel } from "../../shared/prompts";
import { Button } from "../../shared/ui/Button";
import { BrandIndexCard } from "../brand-citations";
import { KpiBar } from "../../shared/ui/KpiBar";
import { PageToolbar } from "../../shared/ui/PageToolbar";
import { SectionTabs } from "../../shared/ui/SectionTabs";
import { AnnotationsStrip } from "../../shared/ui/AnnotationsStrip";
import { theme } from "../../shared/theme";

type Grain = "week" | "month";

function presenceOf(kpis: unknown): string {
  const totals = (kpis as { totals?: { presence_rate?: number; share_of_voice?: number } } | null)?.totals;
  const rate = totals?.presence_rate ?? totals?.share_of_voice;
  if (typeof rate !== "number") return "sin medición";
  return `${(rate * 100).toFixed(1)}% presencia`;
}

function citationEffect(compare: KpiCompare | null): string | null {
  const effect = compare?.effects?.share_of_voice;
  if (!effect) return null;
  const repeated = (effect.repeated ?? 0) * 100;
  const added = (effect.added ?? 0) * 100;
  if (Math.abs(repeated) < 0.3 && Math.abs(added) < 0.3) return null;
  const cites = compare?.citations;
  const prefix = cites ? `Citas ${cites.own}/${cites.universe} · ` : "";
  return `${prefix}repetidos ${repeated.toFixed(1)} pp · nuevos ${added.toFixed(1)} pp`;
}

export function ExecutiveTab() {
  const [searchParams, setSearchParams] = useSearchParams();
  const grain: Grain = searchParams.get("grain") === "month" ? "month" : "week";
  const periodParam = searchParams.get("period") || "";
  const [report, setReport] = useState<ExecutiveReport | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [copied, setCopied] = useState(false);
  const [shareUrl, setShareUrl] = useState<string | null>(null);
  const [composition, setComposition] = useState<"lfl" | "full">("lfl");
  const [notes, setNotes] = useState<{ id: number; week?: string; note: string; kind: string }[]>([]);
  const [noteDraft, setNoteDraft] = useState("");
  const [notesRevision, setNotesRevision] = useState(0);
  const [reportMarket, setReportMarket] = useState(getActiveMarket() || "es");

  const load = useCallback(async (g: Grain, comp: "lfl" | "full", period?: string, market?: string) => {
    try {
      setLoading(true);
      setError(null);
      // Avoid MoM labels over stale WoW payload (and vice versa) while fetching.
      setReport(null);
      const r = await api.executiveReport({
        grain: g,
        composition: comp,
        period: period || undefined,
        market: market || reportMarket,
      });
      setReport(r);
      // Keep the fresh weekly landing unpinned. Writing the week into the URL
      // would make the next request a historical rollup instead of latest_run.
      if (r.snapshot !== "latest_run" && r.period && r.period !== period) {
        setSearchParams(
          (prev) => {
            const next = new URLSearchParams(prev);
            next.set("grain", g);
            next.set("period", String(r.period));
            return next;
          },
          { replace: true },
        );
      }
    } catch (e) {
      setError(e instanceof Error ? e.message : "Error cargando informe ejecutivo");
    } finally {
      setLoading(false);
    }
  }, [setSearchParams, reportMarket]);

  useEffect(() => {
    void api.annotations().then((r) => setNotes(r.items || [])).catch(() => setNotes([]));
  }, [report?.period]);

  useEffect(() => {
    void load(grain, composition, periodParam || undefined, reportMarket);
  }, [grain, composition, periodParam, load, reportMarket]);

  async function copyMarkdown() {
    if (!report?.markdown) return;
    await navigator.clipboard.writeText(report.markdown);
    setCopied(true);
    window.setTimeout(() => setCopied(false), 2000);
  }

  function downloadMarkdown() {
    if (!report?.markdown) return;
    const reportGrain = report.grain ?? grain;
    const prefix = reportGrain === "month" ? "aeo-monthly" : "aeo-weekly";
    const base = `${prefix}-${report.period || "latest"}`;
    downloadBlob(`${base}.md`, report.markdown, "text/markdown;charset=utf-8");
    // Same execution: sibling JSON for the hub importer (month only).
    // Deferred so browsers do not treat the second save as a blocked popup.
    if (reportGrain === "month" && report.export) {
      window.setTimeout(() => {
        downloadBlob(
          `${base}.json`,
          JSON.stringify(report.export, null, 2),
          "application/json;charset=utf-8",
        );
      }, 100);
    }
  }

  async function createShareLink() {
    try {
      const week = grain === "week" ? report?.period || undefined : undefined;
      const res = await api.shareWeeklyReport({ week, cohort: "d2_base", market: reportMarket });
      const url = `${window.location.origin}${res.path}`;
      setShareUrl(url);
      await navigator.clipboard.writeText(url);
    } catch {
      setShareUrl(null);
    }
  }

  // Labels follow the loaded report grain, not the toggle alone (prevents Mes+2026-W30 mismatch).
  const displayGrain: Grain = report?.grain ?? grain;
  const n = report?.narrative;
  const periodLabel =
    displayGrain === "month"
      ? report?.period_closed
        ? "Mes cerrado"
        : "Mes"
      : report?.partial
        ? "Semana (parcial)"
        : "Semana";
  const compareTag = displayGrain === "month" ? "MoM" : "WoW";
  const compareData = (report?.compare as KpiCompare | null | undefined) ?? null;
  const fresh = report?.snapshot === "latest_run";
  const runBits = [
    report?.kpis?.run_id ? report.kpis.run_id : null,
    report?.kpis?.llm_run_id && report.kpis.llm_run_id !== report.kpis.run_id
      ? `LLM ${report.kpis.llm_run_id}`
      : null,
  ]
    .filter(Boolean)
    .join(" · ");
  const scopeLabel = fresh
    ? `Hoy · ${report?.period ?? "—"}${runBits ? ` · ${runBits}` : ""}`
    : displayGrain === "month"
      ? `Histórico MoM · ${report?.period ?? "—"}${report?.period_closed ? " · mes cerrado" : ""}`
      : `Ejecutivo WoW · ${report?.period ?? "—"}${report?.partial ? " (parcial)" : ""}`;

  function setGrain(next: Grain) {
    setSearchParams(
      (prev) => {
        const q = new URLSearchParams(prev);
        q.set("grain", next);
        q.delete("period"); // resolve closed period for the new grain
        return q;
      },
      { replace: true },
    );
  }
  const owned = report?.owned_citations ?? [];
  const citationsHref = (() => {
    const q = new URLSearchParams();
    q.set("ownership", "own");
    q.set("grain", displayGrain);
    if (report?.period) q.set("period", report.period);
    return `/citations?${q.toString()}`;
  })();

  function pct(v?: number | null) {
    if (v == null || Number.isNaN(v)) return "—";
    return `${(v * 100).toFixed(1)}%`;
  }

  return (
    <div style={styles.wrap}>
      {error && <p style={styles.error}>{error}</p>}
      <PageToolbar>
        <label style={{ display: "flex", alignItems: "center", gap: 8, fontSize: 13 }}>
          Informe
          <select
            aria-label="Mercado del informe"
            value={reportMarket}
            onChange={(event) => setReportMarket(event.target.value)}
          >
            <option value={getActiveMarket() || "es"}>Este mercado</option>
            <option value="global">Global</option>
          </select>
        </label>
        <SectionTabs
          label="Periodo"
          value={grain}
          tabs={[
            { id: "week", label: "Semanal (WoW)" },
            { id: "month", label: "Mensual (MoM)" },
          ]}
          onChange={setGrain}
        />
        <Button variant="primary" onClick={() => void copyMarkdown()} disabled={!report?.markdown}>
          {copied ? "Copiado" : "Copiar Markdown"}
        </Button>
        <Button onClick={downloadMarkdown} disabled={!report?.markdown}>
          {(report?.grain ?? grain) === "month" && report?.export ? "Descargar .md + .json" : "Descargar .md"}
        </Button>
        <Button onClick={() => setComposition(composition === "lfl" ? "full" : "lfl")}>
          {composition === "lfl" ? "Ver catálogo completo" : "Ver like-for-like"}
        </Button>
        <Button onClick={() => void load(grain, composition, periodParam || undefined, reportMarket)}>Recargar</Button>
        <Button onClick={() => void createShareLink()} disabled={grain !== "week"}>
          {shareUrl ? "Enlace copiado" : "Compartir informe"}
        </Button>
      </PageToolbar>
      {shareUrl && (
        <p style={{ margin: "4px 0 8px", fontSize: 13 }}>
          Solo lectura: <a href={shareUrl}>{shareUrl}</a>
        </p>
      )}
      <section style={styles.leadCard}>
        <p style={styles.kicker}>
          {loading && !report
            ? "Cargando resumen…"
            : fresh
              ? "Dato de hoy"
              : displayGrain === "month"
                ? "Histórico mensual"
                : "Semana concreta"}
        </p>
        <h2 style={styles.leadTitle}>
          {loading && !report
            ? `Cargando resumen ${grain === "month" ? "mensual" : "semanal"}…`
            : n?.tldr || n?.headline || `Resumen ${displayGrain === "month" ? "mensual" : "semanal"} AEO`}
        </h2>
        <p style={styles.leadMeta}>
          {loading && !report
            ? "…"
            : `${periodLabel} ${report?.period ?? "—"}` +
              (report?.previous_period ? ` · vs ${report.previous_period} (${compareTag})` : "") +
              (runBits ? ` · ${runBits}` : "")}
        </p>
      </section>

      <div style={styles.chips}>
        {report?.llm_denominator?.ratio_label ? (
          <span style={styles.chip}>
            LLM {report.llm_denominator.ratio_label}
            {report.llm_denominator.week ? ` · ${report.llm_denominator.week}` : ""}
          </span>
        ) : null}
        {citationEffect(compareData) && (
          <span style={styles.chip}>{citationEffect(compareData)}</span>
        )}
      </div>

      {compareData?.overlap_rate != null && compareData.overlap_rate < 0.8 && (
        <p style={styles.error}>
          Solape de prompts {Math.round(compareData.overlap_rate * 100)}% (por debajo del 80%).
          El delta like-for-like no representa el catálogo completo.
        </p>
      )}

      <AnnotationsStrip
        period={report?.period}
        previousPeriod={report?.previous_period}
        revision={notesRevision}
      />

      {report?.kind === "global" && (
        <section style={styles.card}>
          <h3 style={styles.h3}>Mercados</h3>
          <ul style={styles.list}>
            {(report.markets || []).map((item) => (
              <li key={item.market_id}>
                {item.label || item.market_id}
                {item.is_base ? " · base" : ""}
                {" · "}
                {presenceOf(item.kpis)}
              </li>
            ))}
          </ul>
          {(report.paired || []).length > 0 && (
            <>
              <h3 style={styles.h3}>Mismo intent</h3>
              <ul style={styles.list}>
                {report.paired?.map((item) => (
                  <li key={`${item.market_id}-${item.prompt_id}`}>
                    {item.base_text} → {item.text}
                    {(item.engines || []).length > 0
                      ? ` · ${item.engines?.map((engine) => engine.engine).filter(Boolean).join(", ")}`
                      : ""}
                  </li>
                ))}
              </ul>
            </>
          )}
        </section>
      )}

      <KpiBar
        kpis={report?.kpis ?? null}
        scopeLabel={scopeLabel}
        compareData={compareData}
        sparkSeries={report?.spark_series ?? null}
        loading={loading}
      />

      <BrandIndexCard summary={report?.brand_citations} loading={loading} />

      <WhatChangedCard
        what={(report as unknown as { what_changed?: WhatChangedPayload })?.what_changed}
        movers={report?.prompt_movers}
      />

      <details style={styles.card}>
        <summary style={styles.h3}>Sistema y notas</summary>
        <form
          style={{ marginTop: 10 }}
          onSubmit={(e) => {
            e.preventDefault();
            if (!noteDraft.trim()) return;
            void api.addAnnotation({ week: report?.period || undefined, note: noteDraft.trim() }).then(() => {
              setNoteDraft("");
              setNotesRevision((n) => n + 1);
              return api.annotations().then((r) => setNotes(r.items || []));
            });
          }}
        >
          <input value={noteDraft} onChange={(e) => setNoteDraft(e.target.value)} placeholder="Nota para esta semana" />
          <button type="submit">Añadir</button>
        </form>
        <ul style={styles.list}>
          {notes
            .filter((item) => item.kind === "aborted" || item.kind === "deploy" || item.kind === "catalog")
            .map((item) => (
              <li key={item.id}>
                {item.week || "—"} · {item.kind} · {item.note}
              </li>
            ))}
          {!notes.some((item) => item.kind === "aborted" || item.kind === "deploy" || item.kind === "catalog") && (
            <li>Sin eventos de sistema.</li>
          )}
        </ul>
      </details>

      {(report?.promotions?.length ?? 0) > 0 && (
        <section style={styles.card}>
          <h3 style={styles.h3}>Promociones de prompts</h3>
          <ul style={styles.list}>
            {report?.promotions?.map((item) => (
              <li key={item.batch_id || item.at}>
                {item.at} · {item.label}
                {item.actor ? ` · ${item.actor}` : ""}
              </li>
            ))}
          </ul>
        </section>
      )}

      {report?.targets && (
        <section style={styles.card}>
          <h3 style={styles.h3}>Objetivos VP (Win back SoV)</h3>
          <ul style={styles.list}>
            {report.kpis?.totals?.rival_domain != null &&
              report.kpis.totals.gap_vs_rival_pp != null && (
                <li>
                  Gap vs rival:{" "}
                  {(report.kpis.totals.gap_vs_rival_pp > 0 ? "+" : "") +
                    Number(report.kpis.totals.gap_vs_rival_pp).toFixed(1)}{" "}
                  pp ({report.kpis.totals.rival_domain})
                  {report.period ? ` · ${report.period}` : ""}
                </li>
              )}
            <li>
              Citation SoV actual:{" "}
              {pct(report.forecast?.actual?.citation_sov)} · target{" "}
              {pct(report.targets.citation_sov)} · extra mile{" "}
              {pct(report.targets.citation_sov_extra_mile)}
              {report.forecast?.gap_to_target?.citation_sov != null && (
                <> · gap {pct(report.forecast.gap_to_target.citation_sov)}</>
              )}
            </li>
            <li>
              Brand visibility actual: {pct(report.forecast?.actual?.brand_visibility)} · target{" "}
              {pct(report.targets.brand_visibility)}
            </li>
            <li>
              Forecast Citation SoV (próx. {report.forecast?.forecast?.citation_sov?.length ?? 0}{" "}
              periodos):{" "}
              {(report.forecast?.forecast?.citation_sov ?? []).map((v) => pct(v)).join(" → ") || "—"}
            </li>
            <li style={{ opacity: 0.7 }}>
              Ventana LFL {report.targets.window_weeks ?? 8} semanas — ajustable en Sistema
              (`vp_sov_target`, `vp_sov_extra_mile`, `vp_window_weeks`).
            </li>
          </ul>
        </section>
      )}

      <div style={styles.grid}>
        <section style={styles.card}>
          <h3 style={styles.h3}>Wins</h3>
          <ul style={styles.list}>
            {(n?.wins ?? []).map((w) => (
              <li key={w}>{w}</li>
            ))}
          </ul>
        </section>
        <section style={styles.card}>
          <h3 style={styles.h3}>Losses</h3>
          <ul style={styles.list}>
            {(n?.losses ?? []).map((w) => (
              <li key={w}>{w}</li>
            ))}
          </ul>
        </section>
        <section style={styles.card}>
          <h3 style={styles.h3}>Acciones</h3>
          <ul style={styles.list}>
            {(n?.actions ?? []).map((w) => (
              <li key={w}>{w}</li>
            ))}
          </ul>
        </section>
      </div>

      <section style={styles.card}>
        <div style={styles.sectionHead}>
          <div>
            <h3 style={styles.h3}>Atribución contenido → cita (URLs propias)</h3>
            <p style={styles.hint}>
              Dominios propios citados en AIO/LLM en el periodo — pieza citable detectada por URL.
            </p>
          </div>
          <Link to={citationsHref} style={styles.linkBtn}>
            Ver informe completo
          </Link>
        </div>
        <ul style={styles.list}>
          {(owned ?? []).slice(0, 10).map((o, i) => (
            <li key={`${o.url}-${o.prompt_id}-${i}`} title={o.prompt_id}>
              {o.url || o.domain} · {o.engine} ·{" "}
              {formatPromptLabel({ prompt_id: o.prompt_id ?? "", text: o.text })}
            </li>
          ))}
          {!owned?.length && <li style={{ opacity: 0.6 }}>Sin citas de URLs propias todavía</li>}
        </ul>
      </section>
    </div>
  );
}

const styles: Record<string, React.CSSProperties> = {
  wrap: { display: "grid", gap: 16 },
  leadCard: {
    background: theme.green400,
    color: theme.white,
    borderRadius: 12,
    padding: 20,
    display: "grid",
    gap: 8,
  },
  leadTitle: {
    margin: 0,
    fontSize: 20,
    lineHeight: 1.35,
    fontWeight: 600,
    color: theme.lime300,
  },
  leadMeta: { margin: 0, fontSize: 13, opacity: 0.85 },
  chips: { display: "flex", flexWrap: "wrap", gap: 8 },
  chip: {
    fontSize: 12,
    background: theme.gray100,
    color: theme.black,
    borderRadius: 999,
    padding: "4px 10px",
  },
  hero: {
    background: theme.green400,
    color: theme.white,
    borderRadius: 12,
    padding: 20,
  },
  heroTop: {
    display: "flex",
    justifyContent: "space-between",
    alignItems: "center",
    gap: 12,
    flexWrap: "wrap",
  },
  toggle: {
    display: "inline-flex",
    border: `1px solid ${theme.gray300}`,
    borderRadius: 8,
    overflow: "hidden",
  },
  toggleActive: {
    background: theme.lime300,
    color: theme.green400,
    border: "none",
    padding: "6px 12px",
    fontWeight: 700,
    cursor: "pointer",
    fontFamily: theme.font,
    fontSize: 13,
  },
  toggleIdle: {
    background: theme.white,
    color: theme.green400,
    border: "none",
    padding: "6px 12px",
    cursor: "pointer",
    fontFamily: theme.font,
    fontSize: 13,
  },
  kicker: { margin: 0, opacity: 0.75, fontSize: 12, textTransform: "uppercase", letterSpacing: "0.04em" },
  h2: { margin: "6px 0", fontSize: 22, color: theme.lime300 },
  meta: { margin: 0, fontSize: 13, opacity: 0.85 },
  actions: { display: "flex", gap: 8, flexWrap: "wrap", marginTop: 14 },
  primary: {
    background: theme.lime300,
    color: theme.green400,
    border: "none",
    borderRadius: 8,
    padding: "8px 14px",
    fontWeight: 700,
    cursor: "pointer",
    fontFamily: theme.font,
  },
  secondary: {
    background: theme.white,
    color: theme.green400,
    border: `1px solid ${theme.gray300}`,
    borderRadius: 8,
    padding: "8px 14px",
    cursor: "pointer",
    fontFamily: theme.font,
  },
  grid: {
    display: "grid",
    gridTemplateColumns: "repeat(auto-fit, minmax(220px, 1fr))",
    gap: 12,
  },
  card: {
    background: theme.white,
    border: `1px solid ${theme.gray300}`,
    borderRadius: 12,
    padding: 16,
  },
  h3: { margin: "0 0 8px", color: theme.green400, fontSize: 15 },
  hint: { margin: "0 0 8px", fontSize: 12, opacity: 0.65 },
  list: { margin: 0, paddingLeft: 18, fontSize: 13, lineHeight: 1.6 },
  error: { color: "#b00020", margin: 0 },
  sectionHead: {
    display: "flex",
    justifyContent: "space-between",
    alignItems: "flex-start",
    gap: 12,
    flexWrap: "wrap",
    marginBottom: 4,
  },
  linkBtn: {
    display: "inline-block",
    background: theme.green400,
    color: theme.white,
    textDecoration: "none",
    borderRadius: 8,
    padding: "8px 12px",
    fontSize: 13,
    fontWeight: 600,
    fontFamily: theme.font,
    whiteSpace: "nowrap",
  },
};
