import { useCallback, useEffect, useMemo, useState } from "react";
import { api, type ClusterCatalog, type PromptDetail, type PromptVisibility } from "../api/api";
import { formatClusterLabel, UNCLUSTERED_ID, UNCLUSTERED_LABEL } from "../clusters";
import { downloadBlob } from "../lib/download";
import { promptDetailFilename, promptDetailToMarkdown } from "../lib/promptDetailMarkdown";
import { formatPromptLabel } from "../prompts";
import { BRAND_NAME, BRAND_NEEDLES } from "../brand";
import { theme } from "../theme";
import { DataTable } from "./DataTable";

const DETAIL_LIST_LIMIT = 40;

type Props = {
  clusters: ClusterCatalog[];
  scope?: { week?: string; run_id?: string; latest_run?: boolean };
};

function mdHeadingStyle(level: number): React.CSSProperties {
  const base: React.CSSProperties = { margin: 0, fontWeight: 800, color: theme.black };
  if (level === 1) return { ...base, fontSize: 14 };
  if (level === 2) return { ...base, fontSize: 13 };
  return { ...base, fontSize: 12 };
}

function escapeRegExp(input: string): string {
  return input.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
}

function highlightText(text: string, needles: string[]): React.ReactNode {
  const terms = needles.map((t) => t.trim()).filter(Boolean);
  if (!text || terms.length === 0) return text;

  const pattern = terms.map(escapeRegExp).join("|");
  if (!pattern) return text;

  const re = new RegExp(`(${pattern})`, "gi");
  const parts = text.split(re);
  return (
    <>
      {parts.map((p, i) => {
        const isHit = i % 2 === 1; // because split keeps the captured group
        if (!p) return null;
        return isHit ? (
          <mark key={i} style={styles.mark}>
            {p}
          </mark>
        ) : (
          <span key={i}>{p}</span>
        );
      })}
    </>
  );
}

function parseInline(text: string, needles: string[]): React.ReactNode[] {
  // Minimal markdown-ish inline: **bold**, [label](url)
  const out: React.ReactNode[] = [];
  const re = /(\*\*[^*]+\*\*|\[[^\]]+\]\([^)]+\))/g;
  let last = 0;
  let m: RegExpExecArray | null;
  while ((m = re.exec(text)) !== null) {
    const start = m.index;
    const token = m[0];
    if (start > last) {
      out.push(<span key={`t-${last}`}>{highlightText(text.slice(last, start), needles)}</span>);
    }

    if (token.startsWith("**") && token.endsWith("**")) {
      const inner = token.slice(2, -2);
      out.push(
        <strong key={`b-${start}`} style={styles.mdStrong}>
          {parseInline(inner, needles)}
        </strong>,
      );
    } else if (token.startsWith("[") && token.includes("](") && token.endsWith(")")) {
      const mid = token.indexOf("](");
      const label = token.slice(1, mid);
      const url = token.slice(mid + 2, -1);
      out.push(
        <a
          key={`l-${start}`}
          href={url}
          target="_blank"
          rel="noreferrer"
          style={styles.mdLink}
        >
          {parseInline(label, needles)}
        </a>,
      );
    } else {
      out.push(<span key={`u-${start}`}>{highlightText(token, needles)}</span>);
    }

    last = start + token.length;
  }
  if (last < text.length) {
    out.push(<span key={`t-${last}`}>{highlightText(text.slice(last), needles)}</span>);
  }
  return out;
}

function renderMarkdownish(text: string, needles: string[]): React.ReactNode {
  const lines = (text || "").replace(/\r\n/g, "\n").split("\n");
  const blocks: React.ReactNode[] = [];

  let i = 0;
  while (i < lines.length) {
    const line = lines[i] ?? "";
    const trimmed = line.trim();

    if (!trimmed) {
      i += 1;
      continue;
    }

    // Headings: #, ##, ###
    const h = /^(#{1,3})\s+(.*)$/.exec(trimmed);
    if (h) {
      const level = h[1].length;
      const content = h[2] || "";
      blocks.push(
        <div key={`h-${i}-${level}`} style={mdHeadingStyle(level)}>
          {parseInline(content, needles)}
        </div>,
      );
      i += 1;
      continue;
    }

    // Unordered list
    if (/^[-*]\s+/.test(trimmed)) {
      const items: string[] = [];
      while (i < lines.length) {
        const t = (lines[i] ?? "").trim();
        if (!/^[-*]\s+/.test(t)) break;
        items.push(t.replace(/^[-*]\s+/, ""));
        i += 1;
      }
      blocks.push(
        <ul key={`ul-${i}`} style={styles.mdUl}>
          {items.map((it, idx) => (
            <li key={idx} style={styles.mdLi}>
              {parseInline(it, needles)}
            </li>
          ))}
        </ul>,
      );
      continue;
    }

    // Ordered list
    if (/^\d+\.\s+/.test(trimmed)) {
      const items: string[] = [];
      while (i < lines.length) {
        const t = (lines[i] ?? "").trim();
        if (!/^\d+\.\s+/.test(t)) break;
        items.push(t.replace(/^\d+\.\s+/, ""));
        i += 1;
      }
      blocks.push(
        <ol key={`ol-${i}`} style={styles.mdOl}>
          {items.map((it, idx) => (
            <li key={idx} style={styles.mdLi}>
              {parseInline(it, needles)}
            </li>
          ))}
        </ol>,
      );
      continue;
    }

    // Paragraph: consume until blank line
    const para: string[] = [trimmed];
    i += 1;
    while (i < lines.length && (lines[i] ?? "").trim()) {
      para.push((lines[i] ?? "").trim());
      i += 1;
    }
    blocks.push(
      <p key={`p-${i}`} style={styles.mdP}>
        {parseInline(para.join(" "), needles)}
      </p>,
    );
  }

  return <div style={styles.mdWrap}>{blocks}</div>;
}

function Dot({ on, label }: { on: boolean; label: string }) {
  return (
    <span
      title={label}
      style={{
        display: "inline-block",
        width: 10,
        height: 10,
        borderRadius: "50%",
        background: on ? theme.green400 : theme.gray300,
      }}
    />
  );
}

export function VisibilityDetail({ clusters, scope }: Props) {
  const [rows, setRows] = useState<PromptVisibility[]>([]);
  const [loadingRows, setLoadingRows] = useState(true);
  const [clusterFilter, setClusterFilter] = useState("");
  const [onlyVisible, setOnlyVisible] = useState(false);
  const [selected, setSelected] = useState<string | null>(null);
  const [detail, setDetail] = useState<PromptDetail | null>(null);
  const [loadingDetail, setLoadingDetail] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    setLoadingRows(true);
    try {
      const data = await api.visibility({
        cluster: clusterFilter === "__none__" ? "__none__" : clusterFilter || undefined,
        ...(scope ?? {}),
      });
      const list = Array.isArray(data) ? data : [];
      setRows(list);
      if (!clusterFilter && list.length === 0) {
        setError("No hay prompts en este periodo. Revisa el alcance o reintenta.");
      } else {
        setError(null);
      }
    } catch (e) {
      setRows([]);
      setError(e instanceof Error ? e.message : "Error cargando visibilidad");
    } finally {
      setLoadingRows(false);
    }
  }, [clusterFilter, scope]);

  useEffect(() => {
    void load();
  }, [load]);

  const engines = useMemo(() => {
    const set = new Set<string>();
    for (const r of rows) for (const l of r.llm) set.add(l.engine);
    return [...set].sort();
  }, [rows]);

  const filtered = useMemo(() => {
    if (!onlyVisible) return rows;
    return rows.filter(
      (r) =>
        r.serp?.brand_cited ||
        r.llm.some((l) => l.mentioned || l.cited),
    );
  }, [rows, onlyVisible]);

  async function openDetail(id: string) {
    setSelected(id);
    setDetail(null);
    setLoadingDetail(true);
    try {
      setDetail(await api.promptDetail(id, scope ?? {}));
    } catch (e) {
      setError(e instanceof Error ? e.message : "Error cargando detalle");
    } finally {
      setLoadingDetail(false);
    }
  }

  return (
    <section style={styles.wrap}>
      {error && <p style={styles.error}>{error}</p>}
      <div style={styles.filters}>
        <label>
          Cluster{" "}
          <select value={clusterFilter} onChange={(e) => setClusterFilter(e.target.value)}>
            <option value="">Todos</option>
            <option value="__none__">{UNCLUSTERED_LABEL}</option>
            {clusters.filter((c) => c.id).map((c) => (
              <option key={c.id} value={c.id}>
                {formatClusterLabel(c.id, c.label)}
              </option>
            ))}
          </select>
        </label>
        <label style={styles.check}>
          <input
            type="checkbox"
            checked={onlyVisible}
            onChange={(e) => setOnlyVisible(e.target.checked)}
          />
          Solo con visibilidad
        </label>
        <span style={styles.count}>
          {loadingRows ? "Cargando prompts…" : `${filtered.length} prompts`}
        </span>
      </div>

      <div style={styles.tableWrap}>
        <DataTable>
<table className="data-table">
          <thead>
            <tr>
              <th style={styles.th}>Prompt</th>
              <th style={styles.th}>Cluster</th>
              <th style={styles.thC}>AIO</th>
              <th style={styles.thC}>SERP cita</th>
              {engines.map((e) => (
                <th key={e} style={styles.thC}>
                  {e}
                </th>
              ))}
              <th style={styles.th}></th>
            </tr>
          </thead>
          <tbody>
            {filtered.map((r) => {
              const byEngine = new Map(r.llm.map((l) => [l.engine, l]));
              return (
                <tr key={r.prompt_id} style={styles.tr}>
                  <td style={styles.td} title={r.prompt_id}>
                    <div style={styles.pid}>{formatPromptLabel(r)}</div>
                    <div style={styles.ptext}>{r.prompt_id}</div>
                  </td>
                  <td style={styles.td}>{formatClusterLabel(r.cluster)}</td>
                  <td style={styles.tdC}>
                    {r.serp ? <Dot on={r.serp.aio_present} label="AIO presente" /> : "—"}
                  </td>
                  <td style={styles.tdC}>
                    {r.serp ? <Dot on={r.serp.brand_cited} label="Marca citada en AIO" /> : "—"}
                  </td>
                  {engines.map((e) => {
                    const l = byEngine.get(e);
                    if (!l) return <td key={e} style={styles.tdC}>—</td>;
                    return (
                      <td key={e} style={styles.tdC}>
                        <span style={styles.llmCell}>
                          <Dot on={l.mentioned} label="Mencionado" />
                          <Dot on={l.cited} label="Citado" />
                        </span>
                      </td>
                    );
                  })}
                  <td style={styles.td}>
                    <button style={styles.btn} onClick={() => openDetail(r.prompt_id)}>
                      Ver
                    </button>
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
</DataTable>
      </div>

      <p style={styles.legend}>
        <Dot on label="" /> visible / mencionado · <Dot on={false} label="" /> no · izq=mención, der=citación
      </p>

      {selected && (
        <DetailDrawer
          detail={detail}
          loading={loadingDetail}
          scope={scope}
          onClose={() => {
            setSelected(null);
            setDetail(null);
          }}
          onRefresh={async () => {
            if (!selected) return;
            try {
              setDetail(await api.promptDetail(selected, scope ?? {}));
            } catch {
              /* ignore refresh errors */
            }
          }}
        />
      )}
    </section>
  );
}

export function PromptDetailDrawer({
  promptId,
  scope,
  onClose,
}: {
  promptId: string;
  scope?: { week?: string; run_id?: string; latest_run?: boolean };
  onClose: () => void;
}) {
  const [detail, setDetail] = useState<PromptDetail | null>(null);
  const [loading, setLoading] = useState(true);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      setDetail(await api.promptDetail(promptId, scope ?? {}));
    } finally {
      setLoading(false);
    }
  }, [promptId, scope]);

  useEffect(() => {
    void load();
  }, [load]);

  return (
    <DetailDrawer
      detail={detail}
      loading={loading}
      scope={scope}
      onClose={onClose}
      onRefresh={load}
    />
  );
}

function DetailDrawer({
  detail,
  loading,
  onClose,
  onRefresh,
}: {
  detail: PromptDetail | null;
  loading: boolean;
  scope?: { week?: string; run_id?: string; latest_run?: boolean };
  onClose: () => void;
  onRefresh?: () => void | Promise<void>;
}) {
  const highlightNeedles = useMemo(() => BRAND_NEEDLES, []);
  const [executing, setExecuting] = useState(false);
  const [execMsg, setExecMsg] = useState<string | null>(null);
  const [activeRunId, setActiveRunId] = useState<string | null>(null);
  const [copied, setCopied] = useState(false);

  useEffect(() => {
    function onKeyDown(e: KeyboardEvent) {
      if (e.key === "Escape") onClose();
    }
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [onClose]);

  useEffect(() => {
    if (!activeRunId) return;
    const id = setInterval(async () => {
      try {
        const active = await api.runActive();
        const stillRunning =
          active.in_progress && active.run?.run_id === activeRunId;
        if (!stillRunning) {
          setActiveRunId(null);
          setExecMsg("Ejecución completada — datos actualizados");
          await onRefresh?.();
        }
      } catch {
        /* ignore poll errors */
      }
    }, 3000);
    return () => clearInterval(id);
  }, [activeRunId, onRefresh]);

  const llmSummary = useMemo(() => {
    if (!detail) return null;
    const total = detail.llm.length;
    const mentioned = detail.llm.reduce((acc, r) => acc + (r.brand_mentioned ? 1 : 0), 0);
    const cited = detail.llm.reduce((acc, r) => acc + (r.brand_cited ? 1 : 0), 0);
    const withSources = detail.llm.reduce((acc, r) => acc + (r.sources?.length ? 1 : 0), 0);
    return { total, mentioned, cited, withSources };
  }, [detail]);

  const exportDisabled = loading || !detail;

  async function copyMarkdown() {
    if (!detail) return;
    await navigator.clipboard.writeText(promptDetailToMarkdown(detail));
    setCopied(true);
    window.setTimeout(() => setCopied(false), 2000);
  }

  function downloadMarkdown() {
    if (!detail) return;
    downloadBlob(
      promptDetailFilename(detail),
      promptDetailToMarkdown(detail),
      "text/markdown;charset=utf-8",
    );
  }

  return (
    <div style={styles.overlay} onClick={onClose}>
      <aside
        style={styles.drawer}
        onClick={(e) => e.stopPropagation()}
        role="dialog"
        aria-modal="true"
        aria-label={detail?.prompt.text ?? "Detalle del prompt"}
      >
        <button type="button" style={styles.close} onClick={onClose} aria-label="Cerrar">
          ✕
        </button>
        {loading && <p>Cargando…</p>}
        {detail && (
          <>
            <header style={styles.dHeader}>
              <div style={styles.dHeaderTop}>
                <div style={styles.dPid} title={detail.prompt.prompt_id}>
                  {detail.prompt.prompt_id}
                </div>
                <button
                  type="button"
                  style={{ ...styles.btn, ...(executing ? styles.btnDisabled : {}) }}
                  disabled={executing}
                  onClick={async () => {
                    setExecuting(true);
                    setExecMsg(null);
                    try {
                      const preview = await api.executePrompt(detail.prompt.prompt_id, false);
                      const cost = preview.estimate?.cost_estimated_usd ?? 0;
                      if (!window.confirm(`Ejecutar este prompt?\n\nCoste estimado: $${cost.toFixed(2)}`)) {
                        return;
                      }
                      const res = await api.executePrompt(detail.prompt.prompt_id, true);
                      setExecMsg(`Ejecución iniciada: ${res.run_id}`);
                      setActiveRunId(res.run_id);
                    } catch (e) {
                      setExecMsg(e instanceof Error ? e.message : "Error iniciando ejecución");
                    } finally {
                      setExecuting(false);
                    }
                  }}
                >
                  Ejecutar
                </button>
                <button
                  type="button"
                  style={{ ...styles.btn, ...(exportDisabled ? styles.btnDisabled : {}) }}
                  disabled={exportDisabled}
                  onClick={() => void copyMarkdown()}
                >
                  {copied ? "Copiado" : "Copiar Markdown"}
                </button>
                <button
                  type="button"
                  style={{ ...styles.btn, ...(exportDisabled ? styles.btnDisabled : {}) }}
                  disabled={exportDisabled}
                  onClick={downloadMarkdown}
                >
                  Descargar .md
                </button>
                <div style={styles.chipRow}>
                  <span style={styles.chip}>{detail.prompt.cluster || UNCLUSTERED_ID}</span>
                  <span style={styles.chip}>tipo {detail.prompt.type}</span>
                  <span style={styles.chip}>
                    {detail.run_id ? `run ${detail.run_id}` : `semana ${detail.week ?? "—"}`}
                  </span>
                </div>
              </div>
              <h3 style={styles.dTitle}>{detail.prompt.text}</h3>
              {execMsg && <div style={styles.muted}>{execMsg}</div>}
            </header>

            <section style={styles.summaryGrid}>
              <div style={styles.summaryCard}>
                <div style={styles.summaryTitle}>Google AIO (SERP)</div>
                {detail.serp ? (
                  <>
                    <div style={styles.summaryKpis}>
                      <span style={styles.kpi}>
                        <span style={styles.kpiLabel}>AIO</span>
                        <span style={styles.kpiValue}>{detail.serp.aio_present ? "sí" : "no"}</span>
                      </span>
                      <span style={styles.kpi}>
                        <span style={styles.kpiLabel}>{`Cita ${BRAND_NAME}`}</span>
                        <span style={styles.kpiValue}>{detail.serp.brand_cited ? "sí" : "no"}</span>
                      </span>
                      <span style={styles.kpi}>
                        <span style={styles.kpiLabel}>Rank</span>
                        <span style={styles.kpiValue}>{detail.serp.aio_rank_absolute ?? "—"}</span>
                      </span>
                    </div>
                    {detail.serp.keyword && <div style={styles.muted}>keyword: {detail.serp.keyword}</div>}
                  </>
                ) : (
                  <div style={styles.muted}>Sin datos SERP para este prompt.</div>
                )}
              </div>

              <div style={styles.summaryCard}>
                <div style={styles.summaryTitle}>LLM (chat)</div>
                {llmSummary ? (
                  <div style={styles.summaryKpis}>
                    <span style={styles.kpi}>
                      <span style={styles.kpiLabel}>Respuestas</span>
                      <span style={styles.kpiValue}>{llmSummary.total}</span>
                    </span>
                    <span style={styles.kpi}>
                      <span style={styles.kpiLabel}>Mentions</span>
                      <span style={styles.kpiValue}>{llmSummary.mentioned}</span>
                    </span>
                    <span style={styles.kpi}>
                      <span style={styles.kpiLabel}>Citations</span>
                      <span style={styles.kpiValue}>{llmSummary.cited}</span>
                    </span>
                    <span style={styles.kpi}>
                      <span style={styles.kpiLabel}>Con fuentes</span>
                      <span style={styles.kpiValue}>{llmSummary.withSources}</span>
                    </span>
                  </div>
                ) : (
                  <div style={styles.muted}>—</div>
                )}
              </div>
            </section>

            {detail.serp && (
              <section style={styles.block}>
                <h4 style={styles.blockH}>Google AIO · detalle</h4>
                <div style={styles.blockMeta}>
                  <span style={styles.chipSoft}>{detail.serp.snapshot_date}</span>
                  <span style={styles.chipSoft}>run {detail.serp.run_id}</span>
                </div>

                {detail.serp.aio_text && (
                  <details style={styles.details} open>
                    <summary style={styles.detailsSummary}>Respuesta AIO</summary>
                    <div style={styles.snippet}>
                      {renderMarkdownish(detail.serp.aio_text, highlightNeedles)}
                    </div>
                  </details>
                )}

                {detail.serp.competitors.length > 0 && (
                  <div style={styles.subBlock}>
                    <div style={styles.subTitle}>Competidores detectados</div>
                    <div style={styles.chipWrap}>
                      {detail.serp.competitors.slice(0, DETAIL_LIST_LIMIT).map((d) => (
                        <span key={d} style={styles.domainChip}>
                          {d}
                        </span>
                      ))}
                    </div>
                  </div>
                )}

                {detail.serp.references.length > 0 && (
                  <div style={styles.subBlock}>
                    <div style={styles.subTitle}>Fuentes</div>
                    <ul style={styles.refs}>
                      {detail.serp.references.slice(0, DETAIL_LIST_LIMIT).map((ref, i) => (
                        <li key={i}>
                          <SourceLink source={ref} />
                        </li>
                      ))}
                    </ul>
                  </div>
                )}
              </section>
            )}

            {detail.llm.map((r) => (
              <section key={r.engine} style={styles.block}>
                <div style={styles.engineHeader}>
                  <h4 style={styles.blockH}>
                    {r.engine}
                    {r.model ? <span style={styles.muted}> · {r.model}</span> : null}
                  </h4>
                  <span
                    style={{
                      ...styles.signal,
                      ...(r.brand_cited
                        ? styles.signalCited
                        : r.brand_mentioned
                          ? styles.signalMention
                          : styles.signalNone),
                    }}
                  >
                    {r.brand_cited ? "citation" : r.brand_mentioned ? "mention" : r.mention_signal}
                  </span>
                </div>
                <div style={styles.blockMeta}>
                  <span style={styles.chipSoft}>{r.snapshot_date}</span>
                  <span style={styles.chipSoft}>run {r.run_id}</span>
                  {r.sources?.length ? (
                    <span style={styles.chipSoft}>{r.sources.length} fuentes</span>
                  ) : (
                    <span style={styles.chipSoft}>sin fuentes</span>
                  )}
                </div>

                {r.response_text ? (
                  <details style={styles.details} open>
                    <summary style={styles.detailsSummary}>Ver respuesta</summary>
                    <div style={styles.snippet}>
                      {renderMarkdownish(r.response_text, highlightNeedles)}
                    </div>
                  </details>
                ) : (
                  <div style={styles.muted}>Sin texto.</div>
                )}

                {r.competitors.length > 0 && (
                  <div style={styles.subBlock}>
                    <div style={styles.subTitle}>Competidores</div>
                    <div style={styles.chipWrap}>
                      {r.competitors.slice(0, DETAIL_LIST_LIMIT).map((d) => (
                        <span key={d} style={styles.domainChip}>
                          {d}
                        </span>
                      ))}
                    </div>
                  </div>
                )}

                {r.sources.length > 0 && (
                  <div style={styles.subBlock}>
                    <div style={styles.subTitle}>Fuentes</div>
                    <ul style={styles.refs}>
                      {r.sources.slice(0, DETAIL_LIST_LIMIT).map((s, i) => (
                        <li key={i}>
                          <SourceLink source={s} />
                        </li>
                      ))}
                    </ul>
                  </div>
                )}
              </section>
            ))}

            {!detail.serp && detail.llm.length === 0 && (
              <p style={styles.dMeta}>Sin datos de ingesta para este prompt todavía.</p>
            )}
          </>
        )}
      </aside>
    </div>
  );
}

function SourceLink({ source }: { source: { domain?: string; url?: string; title?: string } }) {
  const label = source.title || source.domain || source.url || "fuente";
  const url = source.url;
  if (!url) return <span>{label}</span>;
  return (
    <a href={url} target="_blank" rel="noreferrer" style={styles.link}>
      {label}
      {source.domain ? <span style={styles.muted}> · {source.domain}</span> : null}
    </a>
  );
}

const styles: Record<string, React.CSSProperties> = {
  wrap: {
    background: theme.white,
    border: `1px solid ${theme.gray300}`,
    borderRadius: 12,
    padding: 16,
    display: "grid",
    gap: 12,
  },
  filters: { display: "flex", gap: 16, alignItems: "center", flexWrap: "wrap" as const },
  check: { display: "flex", gap: 6, alignItems: "center", fontSize: 14 },
  count: { marginLeft: "auto", fontSize: 12, opacity: 0.6 },
  tableWrap: { overflowX: "auto" as const },
  table: { width: "100%", borderCollapse: "collapse" as const, fontSize: 13 },
  th: { textAlign: "left" as const, padding: "8px 10px", borderBottom: `2px solid ${theme.gray300}`, fontSize: 12, opacity: 0.7 },
  thC: { textAlign: "center" as const, padding: "8px 6px", borderBottom: `2px solid ${theme.gray300}`, fontSize: 12, opacity: 0.7 },
  tr: { borderBottom: `1px solid ${theme.gray100}` },
  td: { padding: "8px 10px", verticalAlign: "top" as const },
  tdC: { padding: "8px 6px", textAlign: "center" as const },
  pid: { fontWeight: 600, fontSize: 13, lineHeight: 1.3 },
  ptext: {
    fontSize: 11,
    opacity: 0.55,
    maxWidth: 420,
    fontFamily: "ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace",
  },
  llmCell: { display: "inline-flex", gap: 4 },
  btn: {
    border: `1px solid ${theme.gray300}`,
    background: theme.white,
    borderRadius: 8,
    padding: "4px 12px",
    cursor: "pointer",
    fontSize: 12,
  },
  btnDisabled: { opacity: 0.6, cursor: "not-allowed" as const },
  legend: { fontSize: 11, opacity: 0.6, margin: 0, display: "flex", gap: 6, alignItems: "center" },
  error: { color: "#b00020", margin: 0 },
  overlay: {
    position: "fixed" as const,
    inset: 0,
    background: "rgba(0,0,0,0.48)",
    display: "flex",
    justifyContent: "flex-end",
    zIndex: 100,
  },
  drawer: {
    width: "min(720px, 96vw)",
    height: "100%",
    background: theme.white,
    padding: 24,
    overflowY: "auto" as const,
    position: "relative" as const,
    boxShadow: "-12px 0 40px rgba(0,0,0,0.18)",
  },
  close: {
    position: "sticky" as const,
    top: 8,
    float: "right" as const,
    zIndex: 3,
    marginBottom: -28,
    border: "none",
    background: theme.white,
    fontSize: 18,
    cursor: "pointer",
    lineHeight: 1,
    padding: "4px 8px",
    borderRadius: 8,
  },
  dHeader: {
    display: "grid",
    gap: 8,
    marginBottom: 12,
    position: "sticky" as const,
    top: 0,
    zIndex: 1,
    background: theme.white,
    paddingTop: 4,
    paddingBottom: 12,
    paddingRight: 36,
    borderBottom: `1px solid ${theme.gray300}`,
  },
  dHeaderTop: { display: "flex", gap: 12, alignItems: "center", flexWrap: "wrap" as const },
  dPid: {
    fontSize: 11,
    fontWeight: 500,
    letterSpacing: 0.3,
    color: theme.black,
    opacity: 0.55,
    fontFamily: "ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace",
  },
  dTitle: { margin: 0, fontSize: 18, color: theme.green400, lineHeight: 1.25 },
  chipRow: { display: "flex", gap: 8, flexWrap: "wrap" as const },
  chip: {
    fontSize: 12,
    padding: "4px 10px",
    borderRadius: 999,
    border: `1px solid ${theme.gray300}`,
    background: theme.white,
    color: theme.black,
  },
  chipSoft: {
    fontSize: 11,
    padding: "3px 8px",
    borderRadius: 999,
    background: theme.white,
    border: `1px solid ${theme.gray300}`,
    color: theme.black,
  },
  summaryGrid: {
    display: "grid",
    gap: 10,
    gridTemplateColumns: "1fr",
    marginBottom: 8,
    marginTop: 12,
  },
  summaryCard: {
    border: `1px solid ${theme.gray300}`,
    borderRadius: 12,
    background: theme.gray100,
    padding: 12,
  },
  summaryTitle: { fontSize: 12, fontWeight: 700, marginBottom: 8, color: theme.black },
  summaryKpis: { display: "flex", gap: 12, flexWrap: "wrap" as const },
  kpi: { display: "grid", gap: 2 },
  kpiLabel: { fontSize: 11, opacity: 0.7 },
  kpiValue: { fontSize: 14, fontWeight: 700, color: theme.black },
  muted: { fontSize: 12, opacity: 0.78, color: theme.black },
  dMeta: { fontSize: 13, opacity: 0.78, color: theme.black, marginTop: 12 },
  link: { color: theme.green400, textDecoration: "none" },
  block: {
    border: `1px solid ${theme.gray300}`,
    borderRadius: 12,
    background: theme.gray100,
    padding: 14,
    marginTop: 12,
  },
  engineHeader: { display: "flex", alignItems: "center", justifyContent: "space-between", gap: 10 },
  blockH: { margin: 0, fontSize: 14 },
  blockMeta: { marginTop: 8, display: "flex", gap: 8, flexWrap: "wrap" as const },
  signal: { fontSize: 11, padding: "3px 10px", borderRadius: 999, border: `1px solid ${theme.gray300}` },
  signalCited: { background: theme.lime300, color: theme.black, borderColor: theme.lime300 },
  signalMention: { background: theme.white, color: theme.black },
  signalNone: { background: theme.white, color: theme.black, opacity: 0.75 },
  details: { marginTop: 10 },
  detailsSummary: { cursor: "pointer", fontSize: 12, fontWeight: 700, color: theme.black },
  snippet: {
    marginTop: 8,
    fontSize: 13,
    lineHeight: 1.6,
    background: theme.white,
    padding: 12,
    borderRadius: 10,
    whiteSpace: "pre-wrap" as const,
    border: `1px solid ${theme.gray300}`,
  },
  mark: {
    background: theme.lime300,
    color: theme.black,
    padding: "0 2px",
    borderRadius: 4,
  },
  subBlock: { marginTop: 10 },
  subTitle: { fontSize: 12, fontWeight: 700, marginBottom: 6 },
  chipWrap: { display: "flex", gap: 6, flexWrap: "wrap" as const },
  domainChip: {
    fontSize: 11,
    padding: "3px 8px",
    borderRadius: 999,
    background: theme.white,
    border: `1px solid ${theme.gray300}`,
  },
  refs: { margin: "6px 0 0", paddingLeft: 18, fontSize: 12, opacity: 0.95 },
  mdWrap: { display: "grid", gap: 10 },
  mdP: { margin: 0, lineHeight: 1.6 },
  mdUl: { margin: 0, paddingLeft: 18, display: "grid", gap: 6 },
  mdOl: { margin: 0, paddingLeft: 18, display: "grid", gap: 6 },
  mdLi: { margin: 0, lineHeight: 1.6 },
  mdStrong: { fontWeight: 700 },
  mdLink: { color: theme.green400, textDecoration: "underline" },
};
