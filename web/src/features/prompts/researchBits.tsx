import { useState, type CSSProperties } from "react";
import {
  api,
  type CandidatePair,
  type Prompt,
  type MetricImpact,
  type ResearchCandidate,
  type ResearchLandscape,
  type ResearchPromptSuggestion,
  type ResearchRaw,
  type UnitCosts,
} from "../../shared/api/api";
import { theme } from "../../shared/theme";
import { DataTable } from "../../shared/ui/DataTable";

export const DEFAULT_UNITS: UnitCosts = { serp_usd: 0.004, llm_usd: 0.035, llm_engines: 3 };

const SOURCE_LABEL: Record<string, string> = {
  seed: "Semilla",
  suggestions: "Sugerencias",
  related: "Relacionadas",
  llm_mentions: "Menciones",
  serp_paa: "PAA",
  serp_related: "Búsquedas relacionadas",
  manual: "Manual",
};

const REC_LABEL: Record<string, string> = {
  track: "Trackear",
  tracked: "Ya trackeado",
  duplicate: "Duplicado",
  review: "Revisar",
  promote: "Promover",
};

export function recommendationOf(p: ResearchPromptSuggestion): string {
  if (p.recommendation) return p.recommendation;
  if (p.kind === "catalog") return "tracked";
  if (p.duplicate_of) return "duplicate";
  if (p.similar_to || p.score < 0.5) return "review";
  if (p.role === "main" || (p.ai_volume ?? 0) > 0 || (p.google_volume ?? 0) > 0) return "track";
  return "review";
}

export function roleLabel(p: ResearchPromptSuggestion): string {
  if (p.kind === "catalog") return "Catálogo";
  if (p.role === "main") return "Principal";
  if ((p.rationale || "").toLowerCase().includes("manual")) return "Manual";
  return "Relacionado";
}

export function executeCostUsd(
  units: UnitCosts,
  opts: { serp?: boolean; chat?: boolean },
): number {
  const serp = opts.serp ? units.serp_usd : 0;
  const chat = opts.chat ? units.llm_usd * units.llm_engines : 0;
  return serp + chat;
}

export function formatUsd(n: number): string {
  return `$${n.toFixed(3)}`;
}

export function formatMetricImpact(impact: MetricImpact): string {
  const weekly = impact.next_weekly;
  const overlap =
    weekly.overlap_if_added == null
      ? "Sin corrida anterior para calcular el solape."
      : `Solape ${(weekly.overlap_if_added * 100).toFixed(1)}% → ${
          weekly.comparable_if_added ? "sigue comparable" : "deja de ser comparable (bajo 80%)"
        }.`;
  const manual =
    impact.manual_execute.enters_week_sov === "no"
      ? "Ejecutar ahora no sustituye el KPI de cabecera y no entra en el SoV de esta semana, porque ya hay corrida weekly."
      : "Ejecutar ahora no sustituye el KPI de cabecera. Entra en el SoV de la semana solo porque aún no hay corrida weekly.";
  return [
    `Ahora: catálogo activo +${impact.now.active_catalog_delta}. Las tasas, el SoV y el gap no cambian.`,
    `Próxima semanal: SERP +${weekly.serp_prompts_delta}, LLM +${weekly.llm_responses_delta}, coste +${formatUsd(weekly.cost_delta_usd)}. ${overlap} El volumen de Google solo pondera el Classic SoV cuando esa corrida guarde el orgánico.`,
    manual,
  ].join("\n");
}

export function ProcessSteps({ active }: { active: "investigate" | "review" | "register" | "execute" }) {
  const steps: { id: typeof active; title: string; body: string }[] = [
    {
      id: "investigate",
      title: "1. Investigar",
      body: "Labs, menciones, SERP, volúmenes e intención. Estimado hasta $0.15. Deep SERP y el LLM van aparte.",
    },
    {
      id: "review",
      title: "2. Revisar",
      body: "Landscape, propuestas y keywords. Quitar una fila solo edita la sesión. No ejecuta nada.",
    },
    {
      id: "register",
      title: "3. Dar de alta",
      body: "Cada selección crea dos candidatos (pregunta de chat y consulta SERP). Aún no entran en los indicadores.",
    },
    {
      id: "execute",
      title: "4. Ejecutar",
      body: "En Candidatos pendientes. Promover activa el prompt. Ejecutar es otro botón y pide confirmación antes.",
    },
  ];
  return (
    <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(180px, 1fr))", gap: 8, margin: "8px 0 14px" }}>
      {steps.map((step) => {
        const on = step.id === active;
        return (
          <div
            key={step.id}
            style={{
              padding: "8px 10px",
              borderRadius: 8,
              border: `1px solid ${on ? theme.green400 : theme.gray300}`,
              background: on ? "#e7f2ee" : theme.gray100,
            }}
          >
            <strong style={{ fontSize: 13, color: theme.green400 }}>{step.title}</strong>
            <p style={{ margin: "4px 0 0", fontSize: 12, color: "#445" }}>{step.body}</p>
          </div>
        );
      })}
    </div>
  );
}

export function RecBadge({ kind }: { kind: string }) {
  const tone =
    kind === "track" || kind === "promote"
      ? { bg: "#e5f6ee", color: "#146c43" }
      : kind === "duplicate"
        ? { bg: "#fde8e8", color: "#9b1c1c" }
        : kind === "tracked"
          ? { bg: theme.gray100, color: "#445" }
          : { bg: "#fff6db", color: "#8a5a00" };
  return (
    <span style={{ ...tone, fontSize: 11, fontWeight: 700, padding: "2px 8px", borderRadius: 999 }}>
      {REC_LABEL[kind] ?? kind}
    </span>
  );
}

export function SourceChips({ counts }: { counts: Record<string, number> | null }) {
  if (!counts) return null;
  const keys = ["seed", "suggestions", "related", "llm_mentions", "serp_paa", "serp_related"];
  return (
    <div style={{ display: "flex", gap: 6, flexWrap: "wrap", marginTop: 8 }}>
      {keys.map((key) => (
        <span key={key} style={{ fontSize: 12, background: theme.white, border: `1px solid ${theme.gray300}`, borderRadius: 999, padding: "2px 8px" }}>
          {SOURCE_LABEL[key] ?? key} {counts[key] ?? 0}
        </span>
      ))}
    </div>
  );
}

function LinkLine({ href, children }: { href?: string; children: string }) {
  if (!href) return <span>{children}</span>;
  return (
    <a href={href} target="_blank" rel="noreferrer" style={{ color: theme.green400 }}>
      {children}
    </a>
  );
}

export function LandscapePanel({
  landscape,
  selected,
  onToggle,
  onConfirm,
  busy,
  disabled,
}: {
  landscape: ResearchLandscape;
  selected: Set<string>;
  onToggle: (domain: string) => void;
  onConfirm: () => void;
  busy: boolean;
  disabled: boolean;
}) {
  const deep = landscape.deep ?? [];
  return (
    <div style={{ marginTop: 12, padding: 12, background: theme.gray100, borderRadius: 8, border: `1px solid ${theme.gray300}` }}>
      <h3 style={{ margin: "0 0 6px", color: theme.green400, fontSize: 15 }}>Landscape SERP</h3>
      <p style={{ color: "#556", fontSize: 13, margin: "4px 0 8px" }}>
        AIO: {landscape.aio_present ? "sí" : "no"} · anuncios {landscape.paid?.length ?? 0} · orgánico{" "}
        {landscape.organic?.length ?? 0} · PAA {landscape.paa?.length ?? 0}
        {deep.length ? ` · Deep SERP ${deep.length}` : ""}
      </p>
      <details>
        <summary style={{ cursor: "pointer", fontSize: 13, fontWeight: 600 }}>Ver orgánicos, anuncios, PAA y citas</summary>
        <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(220px, 1fr))", gap: 12, marginTop: 8 }}>
          <div>
            <strong style={{ fontSize: 12 }}>Orgánico</strong>
            <ul style={{ margin: "6px 0", paddingLeft: 18, fontSize: 12 }}>
              {(landscape.organic ?? []).map((row) => (
                <li key={`${row.domain}-${row.rank_absolute}-${row.url}`}>
                  #{row.rank_absolute ?? "?"} {row.domain}
                  {row.title ? ` — ${row.title}` : ""}
                  {row.url ? (
                    <>
                      {" "}
                      <LinkLine href={row.url}>abrir</LinkLine>
                    </>
                  ) : null}
                </li>
              ))}
            </ul>
          </div>
          <div>
            <strong style={{ fontSize: 12 }}>Anuncios</strong>
            {(landscape.paid ?? []).length === 0 && <p style={{ fontSize: 12, color: "#889" }}>Sin anuncios</p>}
            <ul style={{ margin: "6px 0", paddingLeft: 18, fontSize: 12 }}>
              {(landscape.paid ?? []).map((ad) => (
                <li key={`${ad.domain}-${ad.title}`}>
                  <strong>{ad.domain || "—"}</strong>
                  {ad.title ? ` — ${ad.title}` : ""}
                  {ad.description ? <div style={{ color: "#556" }}>{ad.description}</div> : null}
                </li>
              ))}
            </ul>
          </div>
          <div>
            <strong style={{ fontSize: 12 }}>People Also Ask</strong>
            <ul style={{ margin: "6px 0", paddingLeft: 18, fontSize: 12 }}>
              {(landscape.paa ?? []).map((q) => (
                <li key={q}>{q}</li>
              ))}
            </ul>
            <strong style={{ fontSize: 12 }}>Búsquedas relacionadas</strong>
            <ul style={{ margin: "6px 0", paddingLeft: 18, fontSize: 12 }}>
              {(landscape.related_searches ?? []).map((q) => (
                <li key={q}>{q}</li>
              ))}
            </ul>
          </div>
          <div>
            <strong style={{ fontSize: 12 }}>Citas del AI Overview</strong>
            <ul style={{ margin: "6px 0", paddingLeft: 18, fontSize: 12 }}>
              {(landscape.aio_citations ?? []).map((cite) => (
                <li key={`${cite.domain}-${cite.url}`}>
                  {cite.domain}
                  {cite.title ? ` — ${cite.title}` : ""}{" "}
                  {cite.url ? <LinkLine href={cite.url}>abrir</LinkLine> : null}
                </li>
              ))}
            </ul>
          </div>
        </div>
        {deep.length > 0 && (
          <div style={{ marginTop: 8 }}>
            <strong style={{ fontSize: 12 }}>Deep SERP (top keywords)</strong>
            {deep.map((block) => (
              <details key={block.keyword} style={{ marginTop: 6 }}>
                <summary style={{ cursor: "pointer", fontSize: 12 }}>
                  {block.keyword} · orgánico {block.organic?.length ?? 0} · PAA {block.paa?.length ?? 0}
                </summary>
                <ul style={{ margin: "6px 0", paddingLeft: 18, fontSize: 12 }}>
                  {(block.organic ?? []).slice(0, 8).map((row) => (
                    <li key={`${block.keyword}-${row.rank_absolute}-${row.domain}`}>
                      #{row.rank_absolute ?? "?"} {row.domain} {row.title ? `— ${row.title}` : ""}
                    </li>
                  ))}
                </ul>
              </details>
            ))}
          </div>
        )}
      </details>
      <div style={{ marginTop: 10 }}>
        <strong style={{ fontSize: 12 }}>Competidores sugeridos</strong>
        <p style={{ fontSize: 12, color: "#556", margin: "4px 0" }}>
          “Añadir al inbox” los guarda como descubiertos (`discovered`). No los marca como trackeados.
        </p>
        <ul style={{ margin: "6px 0", paddingLeft: 0, listStyle: "none", fontSize: 12 }}>
          {(landscape.competitor_domains ?? []).slice(0, 12).map((d) => (
            <li key={d}>
              <label style={{ display: "flex", gap: 6, alignItems: "center" }}>
                <input type="checkbox" checked={selected.has(d)} onChange={() => onToggle(d)} disabled={disabled} />
                {d}
              </label>
            </li>
          ))}
        </ul>
        <button type="button" onClick={onConfirm} disabled={busy || selected.size === 0 || disabled} style={btnSecondary}>
          {busy ? "Guardando…" : `Añadir al inbox (${selected.size})`}
        </button>
      </div>
    </div>
  );
}

export function TrackPromptsTable({
  rows,
  selected,
  units,
  disabled,
  onToggle,
  onToggleAll,
  allSelected,
  onRemove,
}: {
  rows: ResearchPromptSuggestion[];
  selected: Set<string>;
  units: UnitCosts;
  disabled: boolean;
  onToggle: (key: string) => void;
  onToggleAll: (checked: boolean) => void;
  allSelected: boolean;
  onRemove: (key: string) => void;
}) {
  return (
    <DataTable>
      <table className="data-table" style={{ marginTop: 8 }}>
        <thead>
          <tr>
            <th style={th}>
              <input type="checkbox" checked={allSelected} onChange={(e) => onToggleAll(e.target.checked)} disabled={disabled} />
            </th>
            <th style={th}>Recomendación</th>
            <th style={th}>Rol</th>
            <th style={th}>Prompt</th>
            <th style={th}>AI vol.</th>
            <th style={th}>Google vol.</th>
            <th style={th}>Coste semanal</th>
            <th style={th} />
          </tr>
        </thead>
        <tbody>
          {rows.length === 0 && (
            <tr>
              <td style={td} colSpan={8}>
                <span style={{ color: "#889", fontSize: 12 }}>Sin propuestas — añade una manualmente o investiga.</span>
              </td>
            </tr>
          )}
          {rows.map((p) => {
            const key = proposalKey(p);
            const rec = recommendationOf(p);
            const catalogType = p.kind === "catalog" ? (p.type === "chat" ? "LLM" : p.type === "serp" ? "SERP" : "SERP+LLM") : null;
            const cost = executeCostUsd(units, {
              serp: p.kind === "catalog" ? p.type !== "chat" : true,
              chat: p.kind === "catalog" ? p.type !== "serp" : true,
            });
            return (
              <tr key={key}>
                <td style={td}>
                  <input
                    type="checkbox"
                    checked={selected.has(key)}
                    onChange={() => onToggle(key)}
                    disabled={p.kind === "catalog" || disabled}
                    title={
                      p.kind === "catalog"
                        ? "Ya está en el catálogo"
                        : p.duplicate_of
                          ? `Duplicado de ${p.duplicate_of}. Puedes forzar el alta.`
                          : undefined
                    }
                  />
                </td>
                <td style={td}>
                  <RecBadge kind={rec} />
                  {p.recommendation_reason ? (
                    <div style={{ fontSize: 11, color: "#667", marginTop: 4 }}>{p.recommendation_reason}</div>
                  ) : null}
                </td>
                <td style={td}>{roleLabel(p)}</td>
                <td style={td}>
                  <div>{p.chat || p.text}</div>
                  {p.serp && p.serp !== (p.chat || p.text) && (
                    <div style={{ fontSize: 11, color: "#667", marginTop: 4 }}>SERP: {p.serp}</div>
                  )}
                  {catalogType && <div style={{ fontSize: 11, color: "#667" }}>Tipo en catálogo: {catalogType}</div>}
                  <details style={{ marginTop: 4 }}>
                    <summary style={{ cursor: "pointer", fontSize: 11 }}>Detalle</summary>
                    <div style={{ fontSize: 12, color: "#334", marginTop: 4 }}>
                      {p.rationale ? <div>{p.rationale}</div> : null}
                      {p.intent ? <div>Intención: {p.intent}</div> : null}
                      {p.source_keyword ? <div>Keyword: {p.source_keyword}</div> : null}
                      {p.prompt_id ? <div>Id: {p.prompt_id}</div> : null}
                      {p.duplicate_of ? <div>Duplicado de {p.duplicate_of}</div> : null}
                      {p.similar_to && !p.duplicate_of ? <div>Similar a {p.similar_to}</div> : null}
                      <div>Score {p.score.toFixed(3)}</div>
                    </div>
                  </details>
                </td>
                <td className="num">{p.ai_volume ?? "—"}</td>
                <td className="num">{p.google_volume ?? "—"}</td>
                <td className="num" title="1 llamada SERP + 3 motores LLM en la próxima corrida semanal">
                  {formatUsd(cost)}
                </td>
                <td style={td}>
                  {p.kind !== "catalog" && (
                    <button type="button" onClick={() => onRemove(key)} disabled={disabled} style={btnGhost}>
                      Quitar
                    </button>
                  )}
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </DataTable>
  );
}

export function proposalKey(p: ResearchPromptSuggestion): string {
  if (p.prompt_id) return `id:${p.prompt_id}`;
  return `${p.kind}|${p.role ?? ""}|${(p.chat || p.text || "").trim()}|${(p.serp || "").trim()}`;
}

export function KeywordsTable({
  rows,
  selected,
  disabled,
  onToggle,
  onToggleAll,
  onRemove,
}: {
  rows: ResearchCandidate[];
  selected: Set<string>;
  disabled: boolean;
  onToggle: (keyword: string) => void;
  onToggleAll: (checked: boolean) => void;
  onRemove: (keyword: string) => void;
}) {
  const all = rows.length > 0 && selected.size === rows.length;
  return (
    <DataTable>
      <table className="data-table" style={{ marginTop: 8 }}>
        <thead>
          <tr>
            <th style={th}>
              <input type="checkbox" checked={all} onChange={(e) => onToggleAll(e.target.checked)} disabled={disabled || rows.length === 0} />
            </th>
            <th style={th}>Keyword</th>
            <th style={th}>Score</th>
            <th style={th}>AI vol.</th>
            <th style={th}>Google vol.</th>
            <th style={th}>Intención</th>
            <th style={th} />
          </tr>
        </thead>
        <tbody>
          {rows.map((row) => (
            <tr key={row.keyword}>
              <td style={td}>
                <input type="checkbox" checked={selected.has(row.keyword)} onChange={() => onToggle(row.keyword)} disabled={disabled} />
              </td>
              <td style={td}>
                <div>{row.keyword}</div>
                <details>
                  <summary style={{ cursor: "pointer", fontSize: 11 }}>Preguntas y fuentes</summary>
                  <div style={{ fontSize: 12, marginTop: 4 }}>
                    {(row.sources ?? []).map((src) => (
                      <span key={src} style={{ marginRight: 6 }}>
                        {SOURCE_LABEL[src] ?? src}
                      </span>
                    ))}
                    <ul style={{ margin: "6px 0", paddingLeft: 18 }}>
                      {(row.sample_questions ?? []).map((q) => (
                        <li key={q}>{q}</li>
                      ))}
                    </ul>
                    {(row.sample_questions ?? []).length === 0 && <div style={{ color: "#889" }}>Sin preguntas de muestra</div>}
                  </div>
                </details>
              </td>
              <td className="num">{row.score.toFixed(3)}</td>
              <td className="num">{row.ai_volume}</td>
              <td className="num">{row.google_volume}</td>
              <td style={td}>{row.intent ?? "—"}</td>
              <td style={td}>
                <button type="button" onClick={() => onRemove(row.keyword)} disabled={disabled} style={btnGhost}>
                  Quitar
                </button>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </DataTable>
  );
}

export function RawDrawer({ sessionId, hasRaw }: { sessionId: string | null; hasRaw?: boolean }) {
  const [raw, setRaw] = useState<ResearchRaw | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [open, setOpen] = useState(false);

  async function load() {
    if (!sessionId || raw) return;
    try {
      setRaw(await api.researchRaw(sessionId));
    } catch (e) {
      setError(e instanceof Error ? e.message : "No se pudo leer el raw");
    }
  }

  return (
    <details
      style={{ marginTop: 12 }}
      onToggle={(e) => {
        if (e.target !== e.currentTarget) return;
        const next = (e.currentTarget as HTMLDetailsElement).open;
        setOpen(next);
        if (next) void load();
      }}
    >
      <summary style={{ cursor: "pointer", fontWeight: 600, fontSize: 13 }}>
        Datos de la investigación {hasRaw ? "" : "(puede estar vacío en sesiones antiguas)"}
      </summary>
      {open && error && <p style={{ color: "#b00020", fontSize: 12 }}>{error}</p>}
      {open && raw && (
        <div style={{ marginTop: 8 }}>
          {(raw.phases ?? []).map((phase) => (
            <details key={phase.phase} style={{ marginBottom: 6 }}>
              <summary style={{ cursor: "pointer", fontSize: 12 }}>
                {phase.phase} · {phase.ok ? "ok" : "error"} · {formatUsd(phase.cost_usd || 0)}
                {phase.error ? ` · ${phase.error}` : ""}
              </summary>
              <pre style={pre}>{JSON.stringify(phase.body ?? null, null, 2)}</pre>
            </details>
          ))}
          {raw.openrouter && (
            <details>
              <summary style={{ cursor: "pointer", fontSize: 12 }}>
                OpenRouter · {raw.openrouter.ok ? raw.openrouter.model || "ok" : raw.openrouter.error || "sin LLM"}
              </summary>
              <pre style={pre}>{JSON.stringify({ usage: raw.openrouter.usage, content: raw.openrouter.content }, null, 2)}</pre>
            </details>
          )}
          {(raw.phases ?? []).length === 0 && !raw.openrouter && (
            <p style={{ fontSize: 12, color: "#889" }}>Esta sesión no tiene raw guardado.</p>
          )}
        </div>
      )}
    </details>
  );
}

export function CandidatesInbox({
  pairs,
  selected,
  units,
  busy,
  highlightSession,
  onToggle,
  onToggleVisible,
  allSelected,
  onPromote,
  onExecute,
  onDiscard,
  onEdit,
  onOpenSession,
}: {
  pairs: CandidatePair[];
  selected: Set<string>;
  units: UnitCosts;
  busy: boolean;
  highlightSession: string | null;
  onToggle: (pairId: string, checked: boolean) => void;
  onToggleVisible: (checked: boolean) => void;
  allSelected: boolean;
  onPromote: (pair: CandidatePair) => void;
  onExecute: (pair: CandidatePair) => void;
  onDiscard: (pair: CandidatePair) => void;
  onEdit: (prompt: Prompt) => void;
  onOpenSession: (sessionId: string) => void;
}) {
  return (
    <DataTable>
      <table className="data-table">
        <thead>
          <tr>
            <th style={th}>
              <input type="checkbox" checked={allSelected} onChange={(e) => onToggleVisible(e.target.checked)} />
            </th>
            <th style={th}>Recomendación</th>
            <th style={th}>Par</th>
            <th style={th}>Volúmenes</th>
            <th style={th}>Coste semanal</th>
            <th style={th}>Acciones</th>
          </tr>
        </thead>
        <tbody>
          {pairs.map((pair) => {
            const halves = pairHalves(pair);
            const singleton = halves.length === 1 && halves[0].prompt_id === pair.pair_id;
            const cluster = halves[0]?.cluster_label || halves[0]?.cluster || "—";
            const cost = executeCostUsd(units, { serp: Boolean(pair.serp), chat: Boolean(pair.chat) });
            const fresh = highlightSession && pair.research_session_id === highlightSession;
            return (
              <tr key={pair.pair_id} style={fresh ? { background: "#f4fbe3" } : undefined}>
                <td style={td}>
                  <input
                    type="checkbox"
                    checked={selected.has(pair.pair_id)}
                    onChange={(e) => onToggle(pair.pair_id, e.target.checked)}
                  />
                </td>
                <td style={td}>
                  <RecBadge kind={pair.recommendation} />
                  <div style={{ fontSize: 11, color: "#667", marginTop: 4 }}>{pair.recommendation_reason}</div>
                </td>
                <td style={td}>
                  <div style={{ fontSize: 11, color: "#667" }}>{cluster}</div>
                  {singleton ? (
                    <div>
                      <strong>{halves[0].type === "serp" ? "SERP" : "Chat"}</strong> {halves[0].text}
                    </div>
                  ) : (
                    <>
                      <div>
                        <strong>Chat</strong> {pair.chat?.text ?? "— falta esta mitad"}
                      </div>
                      <div style={{ marginTop: 4 }}>
                        <strong>SERP</strong> {pair.serp?.text ?? "— falta esta mitad"}
                      </div>
                    </>
                  )}
                  <div style={{ fontSize: 11, color: "#667", marginTop: 4 }}>
                    {pair.source_keyword || "sin keyword"} {pair.seed_keyword ? `· semilla ${pair.seed_keyword}` : ""}
                  </div>
                  <details style={{ marginTop: 4 }}>
                    <summary style={{ cursor: "pointer", fontSize: 11 }}>Investigación y efecto en indicadores</summary>
                    <div style={{ fontSize: 12, marginTop: 6 }}>
                      {pair.research_session_id ? (
                        <>
                          <div>Intención: {pair.intent || "—"}</div>
                          <div>Fuentes: {(pair.sources ?? []).join(", ") || "—"}</div>
                          <div>Coste de la investigación: {pair.session_cost_usd != null ? formatUsd(pair.session_cost_usd) : "—"}</div>
                          <ul style={{ margin: "6px 0", paddingLeft: 18 }}>
                            {(pair.sample_questions ?? []).map((q) => (
                              <li key={q}>{q}</li>
                            ))}
                          </ul>
                          <button type="button" style={btnGhost} onClick={() => onOpenSession(pair.research_session_id || "")}>
                            Abrir sesión
                          </button>
                          {pair.has_raw ? <RawDrawer sessionId={pair.research_session_id} hasRaw /> : <div>Sin raw en esta sesión.</div>}
                        </>
                      ) : (
                        <div>Sin investigación asociada.</div>
                      )}
                      <pre style={{ ...pre, whiteSpace: "pre-wrap" }}>{formatMetricImpact(pair.metric_impact)}</pre>
                      <div style={{ display: "flex", gap: 8, marginTop: 6 }}>
                        {pair.chat && (
                          <button type="button" style={btnGhost} onClick={() => onEdit(pair.chat!)}>
                            Editar chat
                          </button>
                        )}
                        {pair.serp && (
                          <button type="button" style={btnGhost} onClick={() => onEdit(pair.serp!)}>
                            Editar SERP
                          </button>
                        )}
                      </div>
                    </div>
                  </details>
                </td>
                <td className="num">
                  AI {Math.max(...halves.map((row) => row.ai_search_volume ?? 0), 0)}
                  <div>Google {Math.max(...halves.map((row) => row.google_search_volume ?? 0), 0)}</div>
                </td>
                <td className="num">{formatUsd(cost)}</td>
                <td style={td}>
                  <button type="button" style={btnPrimary} disabled={busy} onClick={() => onPromote(pair)}>
                    Promover
                  </button>
                  <button type="button" style={btnPrimary} disabled={busy} onClick={() => onExecute(pair)}>
                    Promover y ejecutar
                  </button>
                  <button type="button" style={btnGhost} disabled={busy} onClick={() => onDiscard(pair)}>
                    Descartar
                  </button>
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </DataTable>
  );
}

export function pairHalves(pair: CandidatePair) {
  return [pair.chat, pair.serp].filter((row): row is NonNullable<typeof row> => Boolean(row));
}

export function pairPromptIds(pair: CandidatePair): string[] {
  return pairHalves(pair).map((row) => row.prompt_id);
}

const th: CSSProperties = {
  textAlign: "left",
  padding: "6px 8px",
  borderBottom: `2px solid ${theme.gray300}`,
  color: "#445",
  fontSize: 12,
};
const td: CSSProperties = {
  padding: "6px 8px",
  borderBottom: `1px solid ${theme.gray100}`,
  verticalAlign: "top",
  fontSize: 13,
};
const btnSecondary: CSSProperties = {
  background: theme.white,
  color: theme.black,
  border: `1px solid ${theme.gray300}`,
  borderRadius: 8,
  padding: "8px 12px",
  fontSize: 12,
  fontWeight: 600,
  cursor: "pointer",
};
const btnPrimary: CSSProperties = {
  background: theme.green400,
  color: theme.white,
  border: "none",
  borderRadius: 6,
  padding: "5px 10px",
  fontSize: 12,
  cursor: "pointer",
  marginRight: 6,
  marginBottom: 4,
};
const btnGhost: CSSProperties = {
  background: "transparent",
  color: theme.black,
  border: `1px solid ${theme.gray300}`,
  borderRadius: 6,
  padding: "5px 10px",
  fontSize: 12,
  cursor: "pointer",
};
const pre: CSSProperties = {
  maxHeight: 220,
  overflow: "auto",
  fontSize: 11,
  background: theme.white,
  padding: 8,
  borderRadius: 6,
};
