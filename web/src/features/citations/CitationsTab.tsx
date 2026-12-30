import { Fragment, useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import {
  ApiError,
  api,
  isColdBuildError,
  type CitationOwnership,
  type CitationRow,
  type CitationsSummary,
  type ClusterCatalog,
} from "../../shared/api/api";
import { asArray } from "../../shared/api/normalize";
import { downloadBlob } from "../../shared/lib/download";
import { formatPromptLabel } from "../../shared/prompts";
import { ErrorBanner } from "../../shared/ui/ErrorBanner";
import { TableSkeleton } from "../../shared/ui/TableSkeleton";
import { Button } from "../../shared/ui/Button";
import { PageToolbar } from "../../shared/ui/PageToolbar";
import { theme } from "../../shared/theme";
import { CitationKpiCards } from "./CitationKpiCards";
import { DataTable } from "../../shared/ui/DataTable";

type Grain = "week" | "month";
type ViewMode = "url" | "domain";

const ALL_ENGINES = [
  { value: "google_ai_mode", label: "Google AI Mode" },
  { value: "", label: "Todos los motores" },
  { value: "google_aio", label: "Google AIO" },
  { value: "chatgpt", label: "ChatGPT" },
  { value: "perplexity", label: "Perplexity" },
  { value: "gemini", label: "Gemini" },
];

type AggUrl = {
  key: string;
  url: string;
  domain: string;
  ownership: "own" | "competitor" | "earned" | "other";
  source_type?: string;
  citations: number;
  engines: string[];
  clusters: string[];
  last_date: string;
  prompts: CitationRow[];
  competitor_status?: string | null;
};

type AggDomain = {
  key: string;
  domain: string;
  ownership: "own" | "competitor" | "earned" | "other";
  source_type?: string;
  citations: number;
  share: number;
  urls: number;
  competitor_status?: string | null;
};

function GeoAuditSection() {
  const [note, setNote] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [items, setItems] = useState<Record<string, unknown>[]>([]);
  const [loadedPrior, setLoadedPrior] = useState(false);
  const [priorityFilter, setPriorityFilter] = useState<"" | "high" | "medium" | "low">("");

  // Load prior audits on mount (F6.2)
  useEffect(() => {
    void api
      .geoAudits({ priority: priorityFilter || undefined, limit: 200 })
      .then((res) => {
        const fetched = res.items || [];
        if (fetched.length > 0 || priorityFilter) {
          setItems(fetched);
          setLoadedPrior(true);
        }
      })
      .catch(() => null);
  }, [priorityFilter]);

  const hasRobotsCol = items.some((r) => r.robots_status !== undefined);
  const hasLlmsCol = items.some((r) => r.llms_txt !== undefined);
  const hasSchemaCol = items.some((r) => r.has_schema !== undefined);

  return (
    <div style={{ display: "grid", gap: 8 }}>
      <div style={{ display: "flex", gap: 8, alignItems: "center", flexWrap: "wrap" }}>
        <select
          value={priorityFilter}
          onChange={(e) => setPriorityFilter(e.target.value as "" | "high" | "medium" | "low")}
          aria-label="Filtrar prioridad GEO"
        >
          <option value="">Todas las prioridades</option>
          <option value="high">Alta</option>
          <option value="medium">Media</option>
          <option value="low">Baja</option>
        </select>
        <button
          type="button"
          disabled={busy}
          onClick={() => {
            setBusy(true);
            setNote(null);
            void api
              .geoAuditEstimate(200)
              .then((est) => {
                const cost = est.estimated_cost_usd.toFixed(2);
                const unit = est.unit_cost_usd.toFixed(2);
                const prior =
                  (est.last_audit_urls ?? 0) > 0
                    ? ` Última auditoría guardada: ${est.last_audit_urls} URLs.`
                    : "";
                const summary = `Tope ${est.urls} URLs · ${est.batches} lotes × $${unit} = $${cost}. ${
                  est.paid ? "Corrida de pago." : "Sin coste de pago (HTTP, sin DataForSEO ni LLM)."
                }${prior}`;
                setNote(summary);
                if (est.paid || est.estimated_cost_usd > 0) {
                  const ok = window.confirm(`${summary}\n\nConfirmar la auditoría de pago?`);
                  if (!ok) return null;
                } else {
                  const ok = window.confirm(`${summary}\n\nLanzar la auditoría GEO?`);
                  if (!ok) return null;
                }
                return api.runGeoAudit(est.cap || 200);
              })
              .then((res) => {
                if (!res) return;
                setItems(res.items || []);
                setNote(`Auditoría GEO: ${res.count} URLs`);
                setLoadedPrior(false);
              })
              .catch((e: unknown) => setNote(e instanceof Error ? e.message : "Error de auditoría"))
              .finally(() => setBusy(false));
          }}
        >
          {busy ? "Auditando…" : "Auditar URLs propias"}
        </button>
        {note ? <span>{note}</span> : null}
        {loadedPrior && items.length > 0 && !note ? (
          <span style={{ fontSize: 12, opacity: 0.65 }}>Última auditoría: {items.length} URLs</span>
        ) : null}
      </div>
      {items.length > 0 && (
        <table className="data-table">
          <thead>
            <tr>
              <th>URL</th>
              <th>Prioridad</th>
              {hasRobotsCol && <th>Robots</th>}
              {hasLlmsCol && <th>llms.txt</th>}
              {hasSchemaCol && <th>Schema</th>}
              <th>Resumen</th>
            </tr>
          </thead>
          <tbody>
            {items.map((item) => (
              <tr key={String(item.url || item.summary)}>
                <td style={{ wordBreak: "break-all", maxWidth: 280 }}>{String(item.url || "")}</td>
                <td>{String(item.priority ?? item.score ?? "—")}</td>
                {hasRobotsCol && <td>{String(item.robots_status ?? "—")}</td>}
                {hasLlmsCol && <td>{String(item.llms_txt ?? "—")}</td>}
                {hasSchemaCol && <td>{item.has_schema ? "✓" : "—"}</td>}
                <td>{String(item.summary || "")}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </div>
  );
}

function ownershipBadge(o: "own" | "competitor" | "earned" | "other" | string) {
  if (o === "own") return "Propia";
  if (o === "earned") return "Earned";
  if (o === "competitor") return "Competidor";
  return "Otro";
}

function sourceTypeBadge(t?: string | null, ownership?: string) {
  if (t) {
    const labels: Record<string, string> = {
      propio: "Propio",
      reddit: "Reddit",
      youtube: "YouTube",
      foro_ugc: "Foro/UGC",
      directorio_review: "Review",
      medio: "Medio",
      blog: "Blog",
      competidor: "Competidor",
      otro: "Otro",
    };
    return labels[t] || t;
  }
  return ownershipBadge(ownership || "other");
}

export function CitationsTab() {
  const [searchParams, setSearchParams] = useSearchParams();

  const grain: Grain = searchParams.get("grain") === "month" ? "month" : "week";
  const period = searchParams.get("period") || "";
  const ownershipParam = searchParams.get("ownership");
  const ownership: CitationOwnership =
    ownershipParam === "own" || ownershipParam === "competitor" || ownershipParam === "all"
      ? ownershipParam
      : "all";
  const engine = searchParams.get("engine") || "";
  const cluster = searchParams.get("cluster") || "";
  const q = searchParams.get("q") || "";

  const [qDraft, setQDraft] = useState(q);
  const [periodDraft, setPeriodDraft] = useState(period);
  // F4 (Ronda 7.1): 'W41' → '2026-W41' — el input libre y los links viejos no
// deben dejar la vista en una semana sin año (0 citas, "parcial").
const normPeriod = (raw: string) => {
  const t = raw.trim();
  const m = /^(?:(\d{4})-)?[Ww](\d{1,2})$/.exec(t);
  if (!m) return t;
  const year = m[1] ?? String(new Date().getFullYear());
  return `${year}-W${String(Number(m[2])).padStart(2, "0")}`;
};

const [view, setView] = useState<ViewMode>("url");
  const [summary, setSummary] = useState<CitationsSummary | null>(null);
  const [items, setItems] = useState<CitationRow[]>([]);
  const [total, setTotal] = useState(0);
  const [clusters, setClusters] = useState<ClusterCatalog[]>([]);
  const [urlRows, setUrlRows] = useState<AggUrl[]>([]);
  const [domainRows, setDomainRows] = useState<AggDomain[]>([]);
  const [urlTotals, setUrlTotals] = useState({ citations: 0, urls: 0, groups: 0 });
  const [domainTotals, setDomainTotals] = useState({ citations: 0, urls: 0, groups: 0 });
  const page = Math.max(0, Number.parseInt(searchParams.get("page") || "0", 10) || 0);
  const aggTotals = view === "domain" ? domainTotals : urlTotals;
  const setPage = (next: number) => {
    const p = new URLSearchParams(searchParams);
    if (next <= 0) p.delete("page");
    else p.set("page", String(next));
    setSearchParams(p, { replace: true });
  };
  const [error, setError] = useState<string | null>(null);
  const [calculating, setCalculating] = useState(false);
  const [coldAttempt, setColdAttempt] = useState(0);
  const [loading, setLoading] = useState(true);
  const coldTimer = useRef<number | null>(null);
  const coldTries = useRef(0);
  const [expanded, setExpanded] = useState<string | null>(null);
  const [exporting, setExporting] = useState(false);
  const [sourceTypes, setSourceTypes] = useState<{ type: string; citations: number; share: number }[]>([]);
  const [sentimentLine, setSentimentLine] = useState("");
  const [social, setSocial] = useState<{
    reddit: { url: string; brand_present?: boolean }[];
    youtube: { url: string; brand_present?: boolean }[];
  } | null>(null);

  useEffect(() => {
    setQDraft(q);
  }, [q]);

  useEffect(() => {
    setPeriodDraft(period);
  }, [period]);

  const syncParams = useCallback(
    (next: {
      grain?: Grain;
      period?: string;
      ownership?: CitationOwnership;
      engine?: string;
      cluster?: string;
      q?: string;
    }) => {
      const p = new URLSearchParams();
      const g = next.grain ?? grain;
      const own = next.ownership ?? ownership;
      const eng = next.engine ?? engine;
      const cl = next.cluster ?? cluster;
      const qq = next.q !== undefined ? next.q : q;

      // F7.4: on grain toggle, restore saved period for the new grain if not explicitly set
      let per: string;
      if (next.period !== undefined) {
        per = next.period;
        // If period is being cleared on grain toggle, try restoring saved period for new grain
        if (per === "" && next.grain && next.grain !== grain) {
          per = window.localStorage.getItem(`citations.period.${g}`) ?? "";
        }
      } else {
        per = period;
      }

      p.set("grain", g);
      if (per) p.set("period", per);
      if (own && own !== "all") p.set("ownership", own);
      if (eng) p.set("engine", eng);
      if (cl) p.set("cluster", cl);
      if (qq) p.set("q", qq);
      // Reset pagination whenever filters change so page 2 never shows stale page-1 rows.
      p.delete("page");
      setSearchParams(p, { replace: true });
    },
    [grain, ownership, engine, cluster, q, period, setSearchParams],
  );

  const loadSeq = useRef(0);
  const loadRef = useRef<() => Promise<void>>(async () => {});

  const load = useCallback(async () => {
    const seq = ++loadSeq.current;
    try {
      setLoading(true);
      setError(null);
      // Keep the previous page on screen (dimmed) until this one arrives, including
      // a cold 504. A hard error below still clears the rows.
      // Ownership must reach summary + BOTH aggregates (Ronda 6 R3b).
      const ownFilter: CitationOwnership =
        ownership === "own" || ownership === "competitor" || ownership === "all"
          ? ownership
          : "all";
      const filters = {
        grain,
        period: period || undefined,
        engine: engine || undefined,
        cluster: cluster || undefined,
        ownership: ownFilter,
        q: q || undefined,
      };
      const [sum, urlAgg, domainAgg, cats, sourceTypeRes, socialRes, sentimentRes] =
        await Promise.all([
          api.citationsSummary({
            grain,
            period: period || undefined,
            engine: engine || undefined,
            cluster: cluster || undefined,
            ownership: ownFilter,
          }),
          api.citationsAggregate({ ...filters, group: "url", limit: 50, offset: page * 50 }),
          api.citationsAggregate({ ...filters, group: "domain", limit: 50, offset: page * 50 }),
          api.promptClusters(),
          api.sourceTypes(grain, period || undefined).catch(() => ({ items: [] })),
          api.citedSocial(grain, period || undefined).catch(() => null),
          api.sentiment().catch(() => null),
        ]);
      // Abort stale responses when the user changed page/filters mid-flight (R3c).
      if (seq !== loadSeq.current) return;
      setSummary(sum);
      const urlItems = (urlAgg.items as unknown as AggUrl[]).map((row) => ({
        ...row,
        prompts: row.prompts ?? [],
        clusters: [],
      }));
      const domainItems = domainAgg.items as unknown as AggDomain[];
      // Client-side belt: if ownership filter is set, drop mismatched rows.
      setUrlRows(
        ownFilter === "all" ? urlItems : urlItems.filter((r) => r.ownership === ownFilter),
      );
      setDomainRows(
        ownFilter === "all" ? domainItems : domainItems.filter((r) => r.ownership === ownFilter),
      );
      setUrlTotals({
        citations: urlAgg.total_citations,
        urls: urlAgg.total_urls,
        groups: urlAgg.total ?? urlAgg.total_groups,
      });
      setDomainTotals({
        citations: domainAgg.total_citations,
        urls: domainAgg.total_urls,
        groups: domainAgg.total ?? domainAgg.total_groups,
      });
      setItems([]);
      setTotal(urlAgg.total_citations);
      if (urlAgg.period && !period) {
        // Resolve default period into the URL without dropping other filters.
        setSearchParams(
          (prev) => {
            if (prev.get("period")) return prev;
            const p = new URLSearchParams(prev);
            p.set("period", String(urlAgg.period));
            if (!p.get("grain")) p.set("grain", grain);
            return p;
          },
          { replace: true },
        );
      }
      setClusters(asArray<ClusterCatalog>(cats));
      setSourceTypes(sourceTypeRes.items || []);
      setSocial(socialRes);
      if (sentimentRes?.classified) {
        const bits = (sentimentRes.by_prompt || [])
          .slice(0, 6)
          .map((row) => `${row.prompt_id}: ${row.sentiment} (${row.n})`);
        setSentimentLine(`${sentimentRes.classified} menciones. ${bits.join(" · ")}`);
      } else {
        setSentimentLine("");
      }
      setCalculating(false);
      setColdAttempt(0);
      coldTries.current = 0;
    } catch (e) {
      if (seq !== loadSeq.current) return;
      const msg = e instanceof Error ? e.message : "Error cargando citas";
      if (isColdBuildError(e)) {
        setCalculating(true);
        setError(null);
        coldTries.current += 1;
        setColdAttempt(coldTries.current);
        if (coldTries.current <= 8) {
          const wait = e instanceof ApiError && e.retryAfterMs > 0 ? e.retryAfterMs : 2000;
          if (coldTimer.current) window.clearTimeout(coldTimer.current);
          coldTimer.current = window.setTimeout(() => {
            void loadRef.current();
          }, wait);
        }
      } else {
        setCalculating(false);
        setError(msg);
        setItems([]);
        setUrlRows([]);
        setDomainRows([]);
        setSummary(null);
      }
    } finally {
      if (seq === loadSeq.current) setLoading(false);
    }
  }, [grain, period, engine, cluster, ownership, q, page, setSearchParams]);

  loadRef.current = load;

  // Restore grain + period from localStorage on first mount (F7.4).
  // H1: rewrite short weeks (W41) to ISO before the first fetch so the
  // request hits the same cache key as the warm entry.
  useEffect(() => {
    const savedGrain = window.localStorage.getItem("citations.grain");
    const urlGrain = searchParams.get("grain");
    const urlPeriod = searchParams.get("period");
    const normalizedUrl = urlPeriod ? normPeriod(urlPeriod) : "";
    if (urlPeriod && normalizedUrl !== urlPeriod) {
      const p = new URLSearchParams(searchParams);
      p.set("period", normalizedUrl);
      setSearchParams(p, { replace: true });
      return;
    }
    if (!urlGrain && (savedGrain === "week" || savedGrain === "month")) {
      const resolvedGrain = savedGrain;
      const savedPeriod = window.localStorage.getItem(`citations.period.${resolvedGrain}`);
      const p = new URLSearchParams(searchParams);
      p.set("grain", resolvedGrain);
      if (savedPeriod && !urlPeriod) p.set("period", normPeriod(savedPeriod));
      setSearchParams(p, { replace: true });
    } else if (urlGrain && !urlPeriod) {
      // grain set in URL but no period — try restoring period for that grain
      const savedPeriod = window.localStorage.getItem(`citations.period.${urlGrain}`);
      if (savedPeriod) {
        const p = new URLSearchParams(searchParams);
        p.set("period", normPeriod(savedPeriod));
        setSearchParams(p, { replace: true });
      }
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => {
    window.localStorage.setItem("citations.grain", grain);
  }, [grain]);

  // Persist period keyed by grain (F7.4)
  useEffect(() => {
    if (period) {
      window.localStorage.setItem(`citations.period.${grain}`, period);
    }
  }, [grain, period]);

  useEffect(() => {
    coldTries.current = 0;
    if (coldTimer.current) window.clearTimeout(coldTimer.current);
    const timer = window.setTimeout(() => {
      void load();
    }, 250);
    return () => {
      window.clearTimeout(timer);
      if (coldTimer.current) window.clearTimeout(coldTimer.current);
      // Invalidate in-flight loads when deps change (page flip / filters).
      loadSeq.current += 1;
    };
  }, [load]);

  const byUrl = useMemo(() => {
    const map = new Map<string, AggUrl>();
    for (const row of items) {
      const url = (row.url || row.domain || "").trim();
      if (!url) continue;
      const key = `${row.ownership}|${url}`;
      let agg = map.get(key);
      if (!agg) {
        agg = {
          key,
          url,
          domain: row.domain || "",
          ownership: row.ownership,
          citations: 0,
          engines: [],
          clusters: [],
          last_date: "",
          prompts: [],
          competitor_status: row.competitor_status,
        };
        map.set(key, agg);
      }
      agg.citations += 1;
      if (row.engine && !agg.engines.includes(row.engine)) agg.engines.push(row.engine);
      if (row.cluster && !agg.clusters.includes(row.cluster)) agg.clusters.push(row.cluster);
      const d = row.snapshot_date || "";
      if (d > agg.last_date) agg.last_date = d;
      agg.prompts.push(row);
    }
    return Array.from(map.values()).sort((a, b) => b.citations - a.citations);
  }, [items]);

  const byDomain = useMemo(() => {
    const map = new Map<string, AggDomain>();
    const totalN = items.length || 1;
    for (const row of items) {
      const domain = (row.domain || "").trim();
      if (!domain) continue;
      const key = `${row.ownership}|${domain}`;
      let agg = map.get(key);
      if (!agg) {
        agg = {
          key,
          domain,
          ownership: row.ownership,
          citations: 0,
          share: 0,
          urls: 0,
          competitor_status: row.competitor_status,
        };
        map.set(key, agg);
      }
      agg.citations += 1;
    }
    // unique URLs per domain
    const urlSets = new Map<string, Set<string>>();
    for (const row of items) {
      const domain = (row.domain || "").trim();
      if (!domain) continue;
      const key = `${row.ownership}|${domain}`;
      if (!urlSets.has(key)) urlSets.set(key, new Set());
      const u = (row.url || "").trim();
      if (u) urlSets.get(key)!.add(u);
    }
    for (const [key, agg] of map) {
      agg.share = agg.citations / totalN;
      agg.urls = urlSets.get(key)?.size ?? 0;
    }
    return Array.from(map.values()).sort((a, b) => b.citations - a.citations);
  }, [items]);

  // F4.2: Only show google_ai_mode engine when there's data for the current period.
  // Derive from loaded urlRows (first page of 50 is sufficient as a heuristic).
  const googleAiModePresent = useMemo(
    () => urlRows.some((r) => r.engines.includes("google_ai_mode")),
    [urlRows],
  );
  const ENGINES = useMemo(
    () => ALL_ENGINES.filter((e) => e.value !== "google_ai_mode" || googleAiModePresent || engine === "google_ai_mode"),
    [googleAiModePresent, engine],
  );

  async function downloadCsv() {
    try {
      setExporting(true);
      const url = api.citationsExportUrl({
        grain,
        period: period || undefined,
        engine: engine || undefined,
        cluster: cluster || undefined,
        ownership: (ownership === "own" || ownership === "competitor" || ownership === "all")
          ? ownership
          : undefined,
        q: q || undefined,
      });
      const res = await fetch(url);
      if (!res.ok) throw new Error(`Export failed: ${res.status}`);
      const text = await res.text();
      downloadBlob(
        `citations-${grain}-${period || "latest"}.csv`,
        text,
        "text/csv;charset=utf-8",
      );
    } catch (e) {
      setError(e instanceof Error ? e.message : "Error exportando CSV");
    } finally {
      setExporting(false);
    }
  }

  return (
    <div style={styles.page}>
      {(loading || calculating) && (
        <p role="status" style={{ margin: 0, fontSize: 14 }}>
          Calculando…
          {coldAttempt > 8 ? " El cálculo sigue en segundo plano." : ""}
        </p>
      )}
      {error && !calculating && (
        <ErrorBanner
          message={error}
          onRetry={() => {
            void load();
          }}
        />
      )}

      <GeoAuditSection />
      {sentimentLine && <p style={{ margin: 0, fontSize: 13 }}>Sentimiento: {sentimentLine}</p>}
      {sourceTypes.length > 0 && (
        <p style={{ margin: 0, fontSize: 13 }}>
          SoV por tipo:{" "}
          {sourceTypes.map((s) => `${s.type} ${(s.share * 100).toFixed(1)}%`).join(" · ")}
        </p>
      )}
      {social && (social.reddit.length > 0 || social.youtube.length > 0) && (
        <section style={styles.card}>
          <h3 style={styles.h3}>Reddit y YouTube citados</h3>
          <p style={{ margin: 0, fontSize: 13 }}>
            Reddit: {social.reddit.filter((r) => r.brand_present).length}/{social.reddit.length} con la marca. YouTube:{" "}
            {social.youtube.filter((r) => r.brand_present).length}/{social.youtube.length} con la marca.
          </p>
          <div style={{ display: "grid", gap: 8, gridTemplateColumns: "1fr 1fr" }}>
            <div>
              <h4 style={{ margin: "8px 0 4px", fontSize: 13 }}>Reddit ({social.reddit.length})</h4>
              <ul style={{ margin: 0, paddingLeft: 18, fontSize: 12, maxHeight: 280, overflow: "auto" }}>
                {social.reddit.map((row) => (
                  <li key={row.url}>
                    {row.brand_present ? "la marca" : "sin la marca"} · {row.url}
                  </li>
                ))}
              </ul>
            </div>
            <div>
              <h4 style={{ margin: "8px 0 4px", fontSize: 13 }}>YouTube ({social.youtube.length})</h4>
              <ul style={{ margin: 0, paddingLeft: 18, fontSize: 12, maxHeight: 280, overflow: "auto" }}>
                {social.youtube.map((row) => (
                  <li key={row.url}>
                    {row.brand_present ? "la marca" : "sin la marca"} · {row.url}
                  </li>
                ))}
              </ul>
            </div>
          </div>
        </section>
      )}
      <PageToolbar>
        <Button variant="primary" onClick={() => void downloadCsv()} disabled={exporting}>
          {exporting ? "Exportando…" : "Descargar CSV"}
        </Button>
      </PageToolbar>

      <section style={styles.filters}>
        <div style={styles.toggle} role="tablist" aria-label="Periodo">
          <button
            type="button"
            style={grain === "week" ? styles.toggleOn : styles.toggleOff}
            onClick={() => syncParams({ grain: "week", period: "" })}
          >
            Semanal
          </button>
          <button
            type="button"
            style={grain === "month" ? styles.toggleOn : styles.toggleOff}
            onClick={() => syncParams({ grain: "month", period: "" })}
          >
            Mensual
          </button>
        </div>

        <label style={styles.field}>
          <span>Periodo</span>
          <input
            style={styles.input}
            value={periodDraft}
            placeholder={grain === "month" ? "YYYY-MM" : "YYYY-Www"}
            onChange={(e) => setPeriodDraft(e.target.value)}
            onBlur={() => syncParams({ period: normPeriod(periodDraft) })}
            onKeyDown={(e) => {
              if (e.key === "Enter") syncParams({ period: normPeriod(periodDraft) });
            }}
          />
        </label>

        <label style={styles.field}>
          <span>Ownership</span>
          <select
            style={styles.input}
            value={ownership}
            onChange={(e) => syncParams({ ownership: e.target.value as CitationOwnership })}
          >
            <option value="all">Todas</option>
            <option value="own">Solo propias</option>
            <option value="competitor">Solo competidores</option>
          </select>
        </label>

        <label style={styles.field}>
          <span>Motor</span>
          <select
            style={styles.input}
            value={engine}
            onChange={(e) => syncParams({ engine: e.target.value })}
          >
            {ENGINES.map((e) => (
              <option key={e.value || "all"} value={e.value}>
                {e.label}
              </option>
            ))}
          </select>
        </label>

        <label style={styles.field}>
          <span>Cluster</span>
          <select
            style={styles.input}
            value={cluster}
            onChange={(e) => syncParams({ cluster: e.target.value })}
          >
            <option value="">Todos</option>
            {clusters.map((c) => (
              <option key={c.id} value={c.id}>
                {c.label || c.id}
              </option>
            ))}
          </select>
        </label>

        <label style={{ ...styles.field, flex: 1, minWidth: 180 }}>
          <span>Buscar</span>
          <input
            style={styles.input}
            value={qDraft}
            placeholder="URL, dominio, prompt…"
            onChange={(e) => setQDraft(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter") {
                syncParams({ q: qDraft });
              }
            }}
          />
        </label>
        <button
          type="button"
          style={styles.secondary}
          onClick={() => syncParams({ q: qDraft })}
        >
          Buscar
        </button>
      </section>

      <CitationKpiCards summary={summary} loading={loading} />

      {!!summary?.insights?.length && (
        <section style={styles.card}>
          <h3 style={styles.h3}>Mejoras detectadas</h3>
          <ul style={styles.insightList}>
            {summary.insights.map((ins, i) => (
              <li key={`${ins.type}-${i}`}>
                <strong>{ins.title}</strong>
                {ins.detail ? ` — ${ins.detail}` : ""}
                {ins.href && (
                  <>
                    {" "}
                    <Link to={ins.href} style={styles.inlineLink}>
                      Abrir
                    </Link>
                  </>
                )}
              </li>
            ))}
          </ul>
        </section>
      )}

      <section style={styles.card}>
        <div style={styles.tableHead}>
          <h3 style={styles.h3}>
            Citas {loading && !urlRows.length ? "…" : `(${aggTotals.citations} citas · ${aggTotals.urls} URLs)`}
            {loading && urlRows.length > 0 && (
              <span style={{ marginLeft: 8, fontSize: 12, fontWeight: 400, opacity: 0.6 }}>actualizando…</span>
            )}
          </h3>
          <div style={styles.toggle}>
            <button
              type="button"
              style={view === "url" ? styles.toggleOn : styles.toggleOff}
              onClick={() => {
                if (view !== "url") {
                  setView("url");
                  setPage(0);
                }
              }}
            >
              Por URL
            </button>
            <button
              type="button"
              style={view === "domain" ? styles.toggleOn : styles.toggleOff}
              onClick={() => {
                if (view !== "domain") {
                  setView("domain");
                  setPage(0);
                }
              }}
            >
              Por dominio
            </button>
          </div>
        </div>
        {loading && !urlRows.length && !domainRows.length && (
          <TableSkeleton rows={8} cols={6} label="Cargando citas" />
        )}
        {aggTotals.groups > 50 && (
          <div style={{ display: "flex", gap: 8, marginBottom: 8 }}>
            <button type="button" disabled={page <= 0} onClick={() => setPage(Math.max(0, page - 1))}>
              Anterior
            </button>
            <span>
              Página {page + 1} / {Math.max(1, Math.ceil(aggTotals.groups / 50))}
            </span>
            <button
              type="button"
              disabled={(page + 1) * 50 >= aggTotals.groups}
              onClick={() => setPage(page + 1)}
            >
              Siguiente
            </button>
          </div>
        )}

        {view === "url" ? (
          <div style={{ ...styles.tableWrap, opacity: loading && urlRows.length > 0 ? 0.6 : 1, transition: "opacity 0.15s" }}>
            <DataTable>
<table className="data-table">
              <thead>
                <tr>
                  <th style={styles.th}>URL</th>
                  <th style={styles.th}>Tipo</th>
                  <th className="num" style={styles.th}>Citas</th>
                  <th style={styles.th}>Motores</th>
                  <th style={styles.th}>Última</th>
                </tr>
              </thead>
              <tbody>
                {urlRows.map((row) => (
                  <Fragment key={row.key}>
                    <tr
                      style={styles.tr}
                      onClick={() => setExpanded(expanded === row.key ? null : row.key)}
                    >
                      <td style={styles.td}>
                        <div style={styles.urlCell}>{row.url}</div>
                        <div style={styles.meta}>{row.domain}</div>
                      </td>
                      <td style={styles.td}>
                        <span
                          style={
                            row.ownership === "own" ? styles.badgeOwn : styles.badgeComp
                          }
                        >
                          {sourceTypeBadge(row.source_type, row.ownership)}
                        </span>
                      </td>
                      <td className="num" style={styles.td}>{row.citations}</td>
                      <td style={styles.td}>{row.engines.join(", ") || "—"}</td>
                      <td style={styles.td}>{row.last_date || "—"}</td>
                    </tr>
                    {expanded === row.key && (
                      <tr>
                        <td colSpan={7} style={styles.expand}>
                          <ul style={styles.promptList}>
                            {row.prompts.slice(0, 20).map((p, idx) => (
                              <li key={`${p.prompt_id}-${p.engine}-${idx}`}>
                                <Link
                                  to={`/detail?prompt_id=${encodeURIComponent(p.prompt_id || "")}`}
                                  style={styles.inlineLink}
                                >
                                  {formatPromptLabel({
                                    prompt_id: p.prompt_id || "",
                                    text: p.prompt_text || p.text,
                                  })}
                                </Link>
                                {" · "}
                                {p.engine}
                                {p.cluster ? ` · ${p.cluster}` : ""}
                              </li>
                            ))}
                          </ul>
                        </td>
                      </tr>
                    )}
                  </Fragment>
                ))}
                {!urlRows.length && !loading && (
                  <tr>
                    <td colSpan={7} style={{ ...styles.td, opacity: 0.6 }}>
                      Sin citas con los filtros actuales
                    </td>
                  </tr>
                )}
              </tbody>
            </table>
</DataTable>
          </div>
        ) : (
          <div style={{ ...styles.tableWrap, opacity: loading && domainRows.length > 0 ? 0.6 : 1, transition: "opacity 0.15s" }}>
            <DataTable>
<table className="data-table">
              <thead>
                <tr>
                  <th style={styles.th}>Dominio</th>
                  <th style={styles.th}>Tipo</th>
                  <th className="num" style={styles.th}>Citas</th>
                  <th className="num" style={styles.th}>Share</th>
                  <th className="num" style={styles.th}>URLs</th>
                  <th style={styles.th}>Status</th>
                </tr>
              </thead>
              <tbody>
                {domainRows.map((row) => (
                  <tr
                    key={row.key}
                    style={styles.tr}
                    onClick={() => {
                      setView("url");
                      syncParams({ q: row.domain });
                    }}
                  >
                    <td style={styles.td}>{row.domain}</td>
                    <td style={styles.td}>
                      <span
                        style={
                          row.ownership === "own" ? styles.badgeOwn : styles.badgeComp
                        }
                      >
                        {sourceTypeBadge(row.source_type, row.ownership)}
                      </span>
                    </td>
                    <td className="num" style={styles.td}>{row.citations}</td>
                    <td className="num" style={styles.td}>{`${(row.share * 100).toFixed(1)}%`}</td>
                    <td className="num" style={styles.td}>{row.urls}</td>
                    <td style={styles.td}>{row.competitor_status || "—"}</td>
                  </tr>
                ))}
                {!domainRows.length && !loading && (
                  <tr>
                    <td colSpan={6} style={{ ...styles.td, opacity: 0.6 }}>
                      Sin dominios con los filtros actuales
                    </td>
                  </tr>
                )}
              </tbody>
            </table>
</DataTable>
          </div>
        )}
      </section>
    </div>
  );
}

const styles: Record<string, React.CSSProperties> = {
  page: { display: "grid", gap: 16 },
  hero: {
    background: theme.green400,
    color: theme.white,
    borderRadius: 12,
    padding: 20,
    display: "flex",
    justifyContent: "space-between",
    alignItems: "flex-start",
    gap: 16,
    flexWrap: "wrap",
  },
  kicker: {
    margin: 0,
    opacity: 0.75,
    fontSize: 12,
    textTransform: "uppercase",
    letterSpacing: "0.04em",
  },
  title: { margin: "6px 0", fontSize: 22, color: theme.lime300 },
  sub: { margin: 0, fontSize: 13, opacity: 0.9, maxWidth: 520 },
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
    padding: "8px 12px",
    cursor: "pointer",
    fontFamily: theme.font,
    fontSize: 13,
    alignSelf: "flex-end",
  },
  filters: {
    display: "flex",
    flexWrap: "wrap",
    gap: 10,
    alignItems: "flex-end",
    background: theme.white,
    border: `1px solid ${theme.gray300}`,
    borderRadius: 12,
    padding: 12,
  },
  field: {
    display: "grid",
    gap: 4,
    fontSize: 11,
    color: theme.green400,
    minWidth: 120,
  },
  input: {
    border: `1px solid ${theme.gray300}`,
    borderRadius: 8,
    padding: "7px 10px",
    fontFamily: theme.font,
    fontSize: 13,
  },
  toggle: {
    display: "inline-flex",
    border: `1px solid ${theme.gray300}`,
    borderRadius: 8,
    overflow: "hidden",
  },
  toggleOn: {
    background: theme.green400,
    color: theme.white,
    border: "none",
    padding: "7px 12px",
    fontWeight: 700,
    cursor: "pointer",
    fontFamily: theme.font,
    fontSize: 13,
  },
  toggleOff: {
    background: theme.white,
    color: theme.green400,
    border: "none",
    padding: "7px 12px",
    cursor: "pointer",
    fontFamily: theme.font,
    fontSize: 13,
  },
  card: {
    background: theme.white,
    border: `1px solid ${theme.gray300}`,
    borderRadius: 12,
    padding: 16,
  },
  h3: { margin: "0 0 10px", color: theme.green400, fontSize: 15 },
  insightList: { margin: 0, paddingLeft: 18, fontSize: 13, lineHeight: 1.55 },
  inlineLink: { color: theme.green400, fontWeight: 600 },
  tableHead: {
    display: "flex",
    justifyContent: "space-between",
    alignItems: "center",
    gap: 12,
    flexWrap: "wrap",
    marginBottom: 8,
  },
  tableWrap: { overflowX: "auto" },
  table: { width: "100%", borderCollapse: "collapse", fontSize: 13 },
  th: {
    textAlign: "left",
    padding: "8px 6px",
    borderBottom: `1px solid ${theme.gray300}`,
    color: theme.green400,
    fontSize: 12,
  },
  tr: { cursor: "pointer" },
  td: {
    padding: "8px 6px",
    borderBottom: `1px solid ${theme.gray300}`,
    verticalAlign: "top",
  },
  urlCell: { wordBreak: "break-all", fontWeight: 600 },
  meta: { fontSize: 11, opacity: 0.65, marginTop: 2 },
  badgeOwn: {
    display: "inline-block",
    background: theme.lime300,
    color: theme.green400,
    borderRadius: 6,
    padding: "2px 8px",
    fontSize: 11,
    fontWeight: 700,
  },
  badgeComp: {
    display: "inline-block",
    background: theme.gray300,
    color: theme.green400,
    borderRadius: 6,
    padding: "2px 8px",
    fontSize: 11,
    fontWeight: 700,
  },
  expand: {
    background: "#f7faf7",
    padding: 12,
  },
  promptList: { margin: 0, paddingLeft: 18, lineHeight: 1.5 },
};
