import { useCallback, useEffect, useMemo, useState } from "react";
import {
  api,
  type Opportunity,
  type OpportunityStatus,
  type OpportunitySummary,
  type OpportunityType,
} from "../../shared/api/api";
import { useAuth } from "../../shared/auth/AuthContext";
import { formatPromptLabel } from "../../shared/prompts";
import { Button } from "../../shared/ui/Button";
import { PageToolbar } from "../../shared/ui/PageToolbar";
import { theme } from "../../shared/theme";
import { OpportunityKpiCards } from "./OpportunityKpiCards";
import { DataTable } from "../../shared/ui/DataTable";
import { RivalStatusBadge } from "../../shared/WhatChanged";

const TYPE_OPTIONS: { value: "" | OpportunityType; label: string }[] = [
  { value: "", label: "Todos los tipos" },
  { value: "gap_visibilidad", label: "Gap de visibilidad" },
  { value: "mejorar_contenido", label: "Mejorar contenido" },
  { value: "cubrir_gap_rival", label: "Cubrir gap de rival" },
  { value: "dominio_emergente", label: "Dominio emergente a valorar" },
  { value: "pr_lb_medios", label: "PR / LB medios" },
  { value: "replicar_estrategia", label: "Replicar estrategia" },
  { value: "recuperar_caida", label: "Recuperar caída" },
  { value: "format_signal", label: "Señal de formato" },
];

function shortUrl(url: string | null | undefined, max = 42): string {
  if (!url) return "";
  try {
    const u = new URL(url);
    const path = `${u.hostname}${u.pathname}`.replace(/\/$/, "");
    return path.length > max ? `${path.slice(0, max - 1)}…` : path;
  } catch {
    return url.length > max ? `${url.slice(0, max - 1)}…` : url;
  }
}

const STATUS_OPTIONS: { value: "" | OpportunityStatus; label: string }[] = [
  { value: "", label: "Todos los estados" },
  { value: "open", label: "Abiertas" },
  { value: "in_progress", label: "En curso" },
  { value: "done", label: "Hechas" },
  { value: "dismissed", label: "Descartadas" },
];

const TYPE_LABEL: Record<string, string> = Object.fromEntries(
  TYPE_OPTIONS.filter((t) => t.value).map((t) => [t.value, t.label]),
);

const STATUS_LABEL: Record<string, string> = Object.fromEntries(
  STATUS_OPTIONS.filter((s) => s.value).map((s) => [s.value, s.label]),
);

function csvEscape(value: string): string {
  if (/[",\n]/.test(value)) return `"${value.replace(/"/g, '""')}"`;
  return value;
}

function exportOpportunitiesCsv(rows: Opportunity[]) {
  const headers = [
    "opportunity_id",
    "status",
    "opportunity_type",
    "title",
    "prompt_id",
    "prompt_text",
    "engine",
    "cluster",
    "rival_domain",
    "impact_score",
    "owner",
    "cited_url",
    "action",
    "source_run_id",
    "source_gap_week",
    "created_at",
    "updated_at",
  ];
  const lines = [headers.join(",")];
  for (const o of rows) {
    lines.push(
      [
        o.opportunity_id,
        o.status,
        o.opportunity_type ?? "",
        o.title ?? "",
        o.prompt_id,
        o.text ?? "",
        o.engine,
        o.cluster ?? "",
        o.rival_domain ?? "",
        o.impact_score ?? "",
        o.owner ?? "",
        o.cited_url ?? "",
        o.action ?? "",
        o.source_run_id ?? "",
        o.source_gap_week ?? "",
        o.created_at ?? "",
        o.updated_at ?? "",
      ]
        .map((v) => csvEscape(String(v)))
        .join(","),
    );
  }
  const blob = new Blob([lines.join("\n")], { type: "text/csv;charset=utf-8" });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = `opportunities-${new Date().toISOString().slice(0, 10)}.csv`;
  a.click();
  URL.revokeObjectURL(url);
}

export function OpportunitiesTab() {
  const { can, isAdmin } = useAuth();
  const [items, setItems] = useState<Opportunity[]>([]);
  const [total, setTotal] = useState(0);
  const [summary, setSummary] = useState<OpportunitySummary | null>(null);
  const [quickWins, setQuickWins] = useState<Opportunity[]>([]);
  const [latestRunOnly, setLatestRunOnly] = useState(true);
  const [listSourceRunId, setListSourceRunId] = useState<string | null>(null);
  const [status, setStatus] = useState<"" | OpportunityStatus>("open");
  const [oppType, setOppType] = useState<"" | OpportunityType>("");
  const [ownerFilter, setOwnerFilter] = useState<string>("");
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [generating, setGenerating] = useState(false);
  const [selected, setSelected] = useState<Opportunity | null>(null);
  const [selectedIds, setSelectedIds] = useState<Set<string>>(new Set());
  const [draftOwner, setDraftOwner] = useState("");
  const [draftNotes, setDraftNotes] = useState("");
  const [saving, setSaving] = useState(false);
  const [bulkBusy, setBulkBusy] = useState(false);
  const [excludeBusy, setExcludeBusy] = useState(false);
  const [page, setPage] = useState(0);
  const pageSize = 50;

  const load = useCallback(async () => {
    try {
      setLoading(true);
      setError(null);
      const [data, sum, qw] = await Promise.all([
        api.opportunities({
          status: status || undefined,
          type: oppType || undefined,
          limit: pageSize,
          offset: page * pageSize,
          latest_run: latestRunOnly || undefined,
          owner: ownerFilter || undefined,
        }),
        api.opportunitySummary({ latest_run: latestRunOnly || undefined }),
        api.opportunityQuickWins({ limit: 5 }),
      ]);
      setItems(data.items ?? []);
      setTotal(data.total ?? 0);
      setListSourceRunId(data.source_run_id ?? sum.last_source_run_id ?? null);
      setSummary(sum);
      setQuickWins(qw.items ?? []);
      setSelectedIds(new Set());
    } catch (e) {
      setError(e instanceof Error ? e.message : "Error cargando oportunidades");
    } finally {
      setLoading(false);
    }
  }, [status, oppType, page, latestRunOnly, ownerFilter]);

  useEffect(() => {
    void load();
  }, [load]);

  useEffect(() => {
    if (!selected) return;
    setDraftOwner(selected.owner ?? "");
    setDraftNotes(selected.notes ?? "");
  }, [selected]);

  const olderOpenCount = summary?.open_older ?? 0;

  const allSelected =
    items.length > 0 && items.every((o) => selectedIds.has(o.opportunity_id));

  function toggleSelect(id: string) {
    setSelectedIds((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  }

  function toggleSelectAll() {
    if (allSelected) setSelectedIds(new Set());
    else setSelectedIds(new Set(items.map((o) => o.opportunity_id)));
  }

  async function onGenerate() {
    try {
      setGenerating(true);
      setError(null);
      const res = await api.generateOpportunities({ enrich: true });
      await load();
      const llm = res.llm_enrich;
      const llmBit =
        llm?.status != null
          ? ` · LLM ${llm.status}${llm.provider ? ` (${llm.provider})` : ""}`
          : "";
      window.alert(
        `Generadas ${res.created} · omitidas ${res.skipped}` +
          (res.candidates_considered != null ? ` · candidatas ${res.candidates_considered}` : "") +
          llmBit,
      );
    } catch (e) {
      setError(e instanceof Error ? e.message : "Error generando oportunidades");
    } finally {
      setGenerating(false);
    }
  }

  async function patchSelected(body: Partial<Opportunity>) {
    if (!selected) return;
    try {
      setSaving(true);
      setError(null);
      const res = await api.updateOpportunity(selected.opportunity_id, body);
      setSelected(res.opportunity);
      await load();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Error actualizando");
    } finally {
      setSaving(false);
    }
  }

  async function bulkStatus(next: OpportunityStatus) {
    const ids = Array.from(selectedIds);
    if (!ids.length) return;
    try {
      setBulkBusy(true);
      setError(null);
      await api.bulkOpportunityStatus(ids, next);
      if (selected && ids.includes(selected.opportunity_id)) {
        setSelected({ ...selected, status: next });
      }
      await load();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Error en acción masiva");
    } finally {
      setBulkBusy(false);
    }
  }

  async function excludeRivalDomain() {
    const domain = selected?.rival_domain;
    if (!domain) return;
    if (
      !window.confirm(
        `¿Excluir «${domain}» de gaps y rivals en futuros análisis?\n(No reescribe oportunidades históricas.)`,
      )
    ) {
      return;
    }
    try {
      setExcludeBusy(true);
      setError(null);
      await api.addGapExcludedDomain(domain);
      window.alert(`Dominio ${domain} añadido a la exclusión de gaps.`);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Error excluyendo dominio");
    } finally {
      setExcludeBusy(false);
    }
  }

  const exportRows = useMemo(() => {
    if (selectedIds.size > 0) {
      return items.filter((o) => selectedIds.has(o.opportunity_id));
    }
    return items;
  }, [items, selectedIds]);

  return (
    <div style={styles.wrap}>
      {error && <p style={styles.error}>{error}</p>}

      <PageToolbar>
        <Button onClick={() => exportOpportunitiesCsv(exportRows)}>
          Exportar CSV{selectedIds.size ? ` (${selectedIds.size})` : ""}
        </Button>
        {can("generate_opportunities") && (
          <Button variant="primary" disabled={generating} onClick={() => void onGenerate()}>
            {generating ? "Generando…" : "Generar desde último run"}
          </Button>
        )}
      </PageToolbar>

      <OpportunityKpiCards summary={summary} loading={loading} />

      {quickWins.length > 0 && (
        <section style={styles.card} aria-label="Quick wins de esta semana">
          <div style={styles.head}>
            <h2 style={styles.h2}>Quick wins de esta semana</h2>
            {listSourceRunId && (
              <span style={styles.meta}>run {listSourceRunId}</span>
            )}
          </div>
          <ul style={styles.quickWinsList}>
            {quickWins.map((qw) => (
              <li key={qw.opportunity_id} style={styles.quickWinItem}>
                <button
                  type="button"
                  style={styles.quickWinBtn}
                  onClick={() => setSelected(qw)}
                >
                  <span style={styles.typeBadge}>
                    {TYPE_LABEL[qw.opportunity_type || ""] || qw.opportunity_type || "—"}
                  </span>
                  <strong style={styles.itemTitle}>
                    {qw.title ||
                      formatPromptLabel({
                        prompt_id: qw.prompt_id,
                        text: qw.text ?? undefined,
                      })}
                  </strong>
                  <span style={styles.meta}>
                    {typeof qw.impact_score === "number" ? qw.impact_score.toFixed(2) : "—"}
                    {qw.effort ? ` · ${qw.effort}` : ""}
                    {qw.rival_domain ? ` · ${qw.rival_domain}` : ""}
                  </span>
                </button>
              </li>
            ))}
          </ul>
        </section>
      )}

      <section style={styles.card}>
        <div style={styles.head}>
          <h2 style={styles.h2}>
            Listado <span style={styles.chip}>{total}</span>
          </h2>
          <span style={{ display: "flex", gap: 8 }}>
            <button type="button" disabled={page <= 0} onClick={() => setPage((n) => Math.max(0, n - 1))}>
              Anterior
            </button>
            <button type="button" disabled={(page + 1) * pageSize >= total} onClick={() => setPage((n) => n + 1)}>
              Siguiente
            </button>
          </span>
        </div>
        <div style={styles.filters}>
          <label style={styles.toggleLabel}>
            <input
              type="checkbox"
              checked={latestRunOnly}
              onChange={(e) => {
                setPage(0);
                setLatestRunOnly(e.target.checked);
              }}
            />
            Solo último run
          </label>
          {latestRunOnly && olderOpenCount > 0 && (
            <button
              type="button"
              style={styles.btn}
              onClick={() => {
                setPage(0);
                setLatestRunOnly(false);
              }}
            >
              Mostrar {olderOpenCount} antiguas
            </button>
          )}
          {listSourceRunId && latestRunOnly && (
            <span style={styles.meta}>run {listSourceRunId}</span>
          )}
          <select
            value={status}
            onChange={(e) => {
              setPage(0);
              setStatus(e.target.value as "" | OpportunityStatus);
            }}
            style={styles.select}
            aria-label="Filtrar por estado"
          >
            {STATUS_OPTIONS.map((o) => (
              <option key={o.value || "all-status"} value={o.value}>
                {o.label}
              </option>
            ))}
          </select>
          <select
            value={oppType}
            onChange={(e) => {
              setPage(0);
              setOppType(e.target.value as "" | OpportunityType);
            }}
            style={styles.select}
            aria-label="Filtrar por tipo"
          >
            {TYPE_OPTIONS.map((o) => (
              <option key={o.value || "all-type"} value={o.value}>
                {o.label}
              </option>
            ))}
          </select>
          <select
            value={ownerFilter}
            onChange={(e) => {
              setPage(0);
              setOwnerFilter(e.target.value);
            }}
            style={styles.select}
            aria-label="Filtrar por owner"
          >
            <option value="">Todos los owners</option>
            <option value="sin_owner">Sin owner</option>
          </select>
          <button type="button" style={styles.btn} onClick={() => void load()}>
            Recargar
          </button>
        </div>
        {summary?.by_type && Object.keys(summary.by_type).length > 0 && (
          <div style={styles.typeChips} role="group" aria-label="Filtrar por tipo">
            <button
              type="button"
              style={{
                ...styles.typeChip,
                ...(oppType === "" ? styles.typeChipActive : {}),
              }}
              onClick={() => {
                setPage(0);
                setOppType("");
              }}
            >
              Todos
            </button>
            {TYPE_OPTIONS.filter((t) => t.value).map((t) => {
              const count = summary.by_type?.[t.value] ?? 0;
              if (!count && oppType !== t.value) return null;
              return (
                <button
                  key={t.value}
                  type="button"
                  style={{
                    ...styles.typeChip,
                    ...(oppType === t.value ? styles.typeChipActive : {}),
                  }}
                  onClick={() => {
                    setPage(0);
                    setOppType(t.value as OpportunityType);
                  }}
                >
                  {t.label} <span style={styles.chip}>{count}</span>
                </button>
              );
            })}
          </div>
        )}
        {selectedIds.size > 0 && (
          <div style={styles.bulkBar}>
            <span style={styles.bulkLabel}>{selectedIds.size} seleccionadas</span>
            <button
              type="button"
              style={styles.btnPrimary}
              disabled={bulkBusy}
              onClick={() => void bulkStatus("in_progress")}
            >
              Aprobar
            </button>
            <button
              type="button"
              style={styles.btn}
              disabled={bulkBusy}
              onClick={() => void bulkStatus("done")}
            >
              Marcar hecha
            </button>
            <button
              type="button"
              style={styles.btnDanger}
              disabled={bulkBusy}
              onClick={() => void bulkStatus("dismissed")}
            >
              Descartar
            </button>
            <button type="button" style={styles.btn} onClick={() => setSelectedIds(new Set())}>
              Limpiar
            </button>
          </div>
        )}
      </section>

      <div style={styles.grid}>
        <section style={{ ...styles.card, minWidth: 0 }}>
          {loading && !items.length && <p style={{ opacity: 0.6 }}>Cargando…</p>}
          {!loading && !items.length && (
            <p style={{ opacity: 0.6, margin: 0 }}>
              Sin oportunidades con estos filtros. Genera desde el último run o créalas desde Gaps.
            </p>
          )}
          {items.length > 0 && (
            <div style={styles.tableWrap}>
              <DataTable>
<table className="data-table" style={{ minWidth: 1120 }}>
                <thead>
                  <tr>
                    <th style={styles.thCheck}>
                      <input
                        type="checkbox"
                        checked={allSelected}
                        onChange={toggleSelectAll}
                        aria-label="Seleccionar todas"
                      />
                    </th>
                    <th style={styles.th}>Tipo</th>
                    <th style={styles.th}>Título / prompt</th>
                    <th style={styles.th}>Motor</th>
                    <th style={styles.th}>Rival</th>
                    <th className="num" style={styles.th} title="comercial × motor × persistencia × rival">
                      Impacto
                    </th>
                    <th className="num" style={styles.th} title="Impacto × sentimiento × citas × volumen">
                      Prioridad
                    </th>
                    <th style={styles.th}>Corrida</th>
                    <th style={styles.th}>Estado</th>
                    <th style={styles.th}>Owner</th>
                  </tr>
                </thead>
                <tbody>
                  {items.map((o) => {
                    const active = selected?.opportunity_id === o.opportunity_id;
                    const runLabel = o.source_run_id
                      ? (o.source_run_id.match(/20\d{2}-W\d{2}|20\d{2}-\d{2}/)?.[0] ||
                          o.source_run_id.slice(0, 16))
                      : "—";
                    const dateLabel = o.created_at ? String(o.created_at).slice(0, 10) : "";
                    return (
                      <tr
                        key={o.opportunity_id}
                        style={{
                          ...styles.tr,
                          ...(active ? styles.trActive : {}),
                        }}
                        onClick={() => setSelected(o)}
                      >
                        <td style={styles.thCheck} onClick={(e) => e.stopPropagation()}>
                          <input
                            type="checkbox"
                            checked={selectedIds.has(o.opportunity_id)}
                            onChange={() => toggleSelect(o.opportunity_id)}
                            aria-label={`Seleccionar ${o.opportunity_id}`}
                          />
                        </td>
                        <td style={styles.td}>
                          <span style={styles.typeBadge}>
                            {TYPE_LABEL[o.opportunity_type || ""] || o.opportunity_type || "—"}
                          </span>
                          {(o.is_latest_run ||
                            (listSourceRunId && o.source_run_id === listSourceRunId)) && (
                            <span style={styles.newBadge}>Nuevo</span>
                          )}
                        </td>
                        <td style={styles.td}>
                          <strong style={styles.itemTitle}>
                            {o.title ||
                              formatPromptLabel({
                                prompt_id: o.prompt_id,
                                text: o.text ?? undefined,
                              })}
                          </strong>
                          {o.cluster && <div style={styles.meta}>{o.cluster}</div>}
                          {o.cited_url && (
                            <div style={styles.meta}>{shortUrl(o.cited_url)}</div>
                          )}
                        </td>
                        <td style={{ ...styles.td, ...styles.metaCell }}>{o.engine}</td>
                        <td style={{ ...styles.td, ...styles.metaCell }}>
                          {o.rival_domain || "—"}
                          {o.rival_domain ? <RivalStatusBadge status={o.rival_status} /> : null}
                        </td>
                        <td
                          className="num"
                          style={{ ...styles.td, ...styles.metaCell }}
                          title="comercial × motor × persistencia × rival"
                        >
                          <span style={styles.impactBarWrap}>
                            <span
                              style={{
                                ...styles.impactBar,
                                width: `${Math.min(
                                  100,
                                  Math.round((Number(o.impact_score) || 0) * 100),
                                )}%`,
                              }}
                            />
                          </span>
                          {typeof o.impact_score === "number" ? o.impact_score.toFixed(2) : "—"}
                        </td>
                        <td className="num" style={{ ...styles.td, ...styles.metaCell }}>
                          {typeof o.priority_score === "number" ? o.priority_score.toFixed(3) : "—"}
                        </td>
                        <td style={{ ...styles.td, ...styles.metaCell }} title={o.source_run_id || undefined}>
                          <div>{runLabel}</div>
                          {dateLabel && <div style={styles.meta}>{dateLabel}</div>}
                        </td>
                        <td style={styles.td}>
                          <span style={styles.status}>{STATUS_LABEL[o.status] || o.status}</span>
                        </td>
                        <td
                          style={{ ...styles.td, ...styles.metaCell }}
                          onClick={(e) => e.stopPropagation()}
                        >
                          <input
                            type="text"
                            defaultValue={o.owner || ""}
                            placeholder="—"
                            aria-label={`Owner ${o.opportunity_id}`}
                            style={styles.inlineOwner}
                            onBlur={(e) => {
                              const next = e.target.value.trim();
                              if (next === (o.owner || "")) return;
                              void api
                                .updateOpportunity(o.opportunity_id, { owner: next || undefined })
                                .then(() => load())
                                .catch(() => undefined);
                            }}
                          />
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
</DataTable>
            </div>
          )}
        </section>

        <section style={{ ...styles.card, ...styles.detailSticky }}>
          {!selected && <p style={{ opacity: 0.6, margin: 0 }}>Selecciona una oportunidad.</p>}
          {selected && (
            <div style={styles.detail}>
              <div style={styles.detailHead}>
                <h3 style={styles.h3}>{selected.title || selected.opportunity_id}</h3>
                <div style={styles.badgeRow}>
                  <span style={styles.typeBadge}>
                    {TYPE_LABEL[selected.opportunity_type || ""] || selected.opportunity_type || "—"}
                  </span>
                  <span style={styles.status}>{STATUS_LABEL[selected.status] || selected.status}</span>
                  {typeof selected.impact_score === "number" && (
                    <span style={styles.impactChip}>impacto {selected.impact_score.toFixed(2)}</span>
                  )}
                  {typeof selected.priority_score === "number" && (
                    <span style={styles.impactChip} title="Impacto × sentimiento × citas × volumen">
                      prioridad {selected.priority_score.toFixed(3)}
                    </span>
                  )}
                </div>
              </div>

              <div style={styles.ctxGrid}>
                <div>
                  <div style={styles.ctxLabel}>Prompt</div>
                  <div style={styles.ctxValue}>
                    {formatPromptLabel({
                      prompt_id: selected.prompt_id,
                      text: selected.text ?? undefined,
                    })}
                  </div>
                  {selected.text && <p style={styles.promptText}>{selected.text}</p>}
                </div>
                <div>
                  <div style={styles.ctxLabel}>Motor / cluster</div>
                  <div style={styles.ctxValue}>
                    {selected.engine}
                    {selected.cluster ? ` · ${selected.cluster}` : ""}
                  </div>
                </div>
                <div>
                  <div style={styles.ctxLabel}>Rival</div>
                  <div style={styles.ctxValue}>{selected.rival_domain || "—"}</div>
                </div>
                <div>
                  <div style={styles.ctxLabel}>Origen</div>
                  <div style={styles.ctxValue}>
                    {selected.source_run_id ? (
                      <a href={`/runs`} style={styles.link}>
                        run {selected.source_run_id}
                      </a>
                    ) : (
                      "—"
                    )}
                    {selected.source_gap_week ? ` · semana ${selected.source_gap_week}` : ""}
                  </div>
                </div>
                <div>
                  <div style={styles.ctxLabel}>Fechas</div>
                  <div style={styles.ctxValue}>
                    creada {selected.created_at?.slice(0, 16) || "—"}
                    {selected.updated_at ? ` · act. ${selected.updated_at.slice(0, 16)}` : ""}
                  </div>
                </div>
              </div>

              {(selected.baseline_at || selected.after_at) && (
                <div style={styles.ctxGrid}>
                  <div>
                    <div style={styles.ctxLabel}>Antes (baseline)</div>
                    <div style={styles.ctxValue}>
                      {selected.baseline_metric != null
                        ? `${(Number(selected.baseline_metric) * 100).toFixed(1)}% presencia`
                        : "—"}
                      {selected.baseline_at ? ` · ${selected.baseline_at.slice(0, 16)}` : ""}
                      {selected.baseline_run_id ? ` · ${selected.baseline_run_id}` : ""}
                    </div>
                  </div>
                  <div>
                    <div style={styles.ctxLabel}>Después</div>
                    <div style={styles.ctxValue}>
                      {selected.after_metric != null
                        ? `${(Number(selected.after_metric) * 100).toFixed(1)}% presencia`
                        : "pendiente de siguiente corrida ok"}
                      {selected.after_at ? ` · ${selected.after_at.slice(0, 16)}` : ""}
                      {selected.after_run_id ? ` · ${selected.after_run_id}` : ""}
                    </div>
                  </div>
                </div>
              )}
              {selected.action && <p style={styles.actionBlock}>{selected.action}</p>}
              {selected.cited_url && (
                <p style={styles.meta}>
                  URL:{" "}
                  <a href={selected.cited_url} target="_blank" rel="noreferrer" style={styles.link}>
                    {selected.cited_url}
                  </a>
                </p>
              )}

              <div style={styles.quickRow}>
                <button
                  type="button"
                  style={styles.btnPrimary}
                  disabled={saving || selected.status === "in_progress"}
                  onClick={() => void patchSelected({ status: "in_progress" })}
                >
                  Aprobar
                </button>
                <button
                  type="button"
                  style={styles.btn}
                  disabled={saving || selected.status === "done"}
                  onClick={() => void patchSelected({ status: "done" })}
                >
                  Hecha
                </button>
                <button
                  type="button"
                  style={styles.btnDanger}
                  disabled={saving || selected.status === "dismissed"}
                  onClick={() => void patchSelected({ status: "dismissed" })}
                >
                  Descartar
                </button>
                {isAdmin && selected.rival_domain && (
                  <button
                    type="button"
                    style={styles.btn}
                    disabled={excludeBusy}
                    onClick={() => void excludeRivalDomain()}
                  >
                    {excludeBusy ? "Excluyendo…" : "Excluir dominio de gaps"}
                  </button>
                )}
              </div>

              <label style={styles.label}>
                Estado
                <select
                  value={selected.status}
                  style={styles.select}
                  disabled={saving}
                  onChange={(e) => void patchSelected({ status: e.target.value })}
                >
                  {STATUS_OPTIONS.filter((s) => s.value).map((s) => (
                    <option key={s.value} value={s.value}>
                      {s.label}
                    </option>
                  ))}
                </select>
              </label>
              <label style={styles.label}>
                Owner
                <input
                  value={draftOwner}
                  onChange={(e) => setDraftOwner(e.target.value)}
                  style={styles.input}
                  placeholder="responsable"
                />
              </label>
              <label style={styles.label}>
                Notas
                <textarea
                  value={draftNotes}
                  onChange={(e) => setDraftNotes(e.target.value)}
                  style={styles.textarea}
                  rows={4}
                />
              </label>
              <button
                type="button"
                style={styles.btnPrimary}
                disabled={saving}
                onClick={() =>
                  void patchSelected({
                    owner: draftOwner || undefined,
                    notes: draftNotes || undefined,
                  })
                }
              >
                {saving ? "Guardando…" : "Guardar owner / notas"}
              </button>
            </div>
          )}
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
  head: {
    display: "flex",
    justifyContent: "space-between",
    gap: 12,
    alignItems: "flex-start",
    flexWrap: "wrap",
  },
  headActions: { display: "flex", gap: 8, flexWrap: "wrap" },
  h2: { margin: 0, color: theme.green400, fontSize: 18 },
  h3: { margin: "0 0 8px", fontSize: 16 },
  hint: { margin: "6px 0 0", opacity: 0.7, fontSize: 13 },
  chip: {
    display: "inline-block",
    marginLeft: 8,
    background: theme.lime300,
    color: theme.black,
    borderRadius: 999,
    padding: "2px 10px",
    fontSize: 13,
    fontWeight: 600,
  },
  filters: { display: "flex", gap: 8, flexWrap: "wrap", marginTop: 12, alignItems: "center" },
  toggleLabel: {
    display: "inline-flex",
    alignItems: "center",
    gap: 6,
    fontSize: 13,
    fontWeight: 600,
    cursor: "pointer",
  },
  typeChips: { display: "flex", gap: 6, flexWrap: "wrap", marginTop: 10 },
  typeChip: {
    fontFamily: theme.font,
    border: `1px solid ${theme.gray300}`,
    borderRadius: 999,
    padding: "4px 10px",
    fontSize: 12,
    background: theme.white,
    cursor: "pointer",
  },
  typeChipActive: {
    background: theme.lime300,
    borderColor: theme.green400,
    fontWeight: 600,
  },
  quickWinsList: { listStyle: "none", margin: "12px 0 0", padding: 0, display: "grid", gap: 8 },
  quickWinItem: { margin: 0 },
  quickWinBtn: {
    width: "100%",
    textAlign: "left",
    display: "flex",
    flexWrap: "wrap",
    alignItems: "center",
    gap: 8,
    fontFamily: theme.font,
    border: `1px solid ${theme.gray300}`,
    borderRadius: 8,
    padding: "10px 12px",
    background: theme.gray100,
    cursor: "pointer",
  },
  newBadge: {
    display: "inline-block",
    marginLeft: 6,
    fontSize: 10,
    fontWeight: 700,
    textTransform: "uppercase",
    letterSpacing: 0.4,
    color: theme.green400,
  },
  impactBarWrap: {
    display: "inline-block",
    width: 36,
    height: 6,
    background: theme.gray300,
    borderRadius: 999,
    marginRight: 6,
    verticalAlign: "middle",
    overflow: "hidden",
  },
  impactBar: {
    display: "block",
    height: "100%",
    background: theme.green400,
    borderRadius: 999,
  },
  bulkBar: {
    display: "flex",
    alignItems: "center",
    gap: 8,
    flexWrap: "wrap",
    marginTop: 12,
    padding: 10,
    background: theme.gray100,
    borderRadius: 8,
  },
  bulkLabel: { fontSize: 13, fontWeight: 600, marginRight: 4 },
  select: {
    fontFamily: theme.font,
    border: `1px solid ${theme.gray300}`,
    borderRadius: 8,
    padding: "8px 10px",
    fontSize: 13,
    background: theme.white,
  },
  input: {
    fontFamily: theme.font,
    border: `1px solid ${theme.gray300}`,
    borderRadius: 8,
    padding: "8px 10px",
    fontSize: 13,
    width: "100%",
    boxSizing: "border-box",
  },
  textarea: {
    fontFamily: theme.font,
    border: `1px solid ${theme.gray300}`,
    borderRadius: 8,
    padding: "8px 10px",
    fontSize: 13,
    width: "100%",
    boxSizing: "border-box",
    resize: "vertical",
  },
  btn: {
    fontFamily: theme.font,
    border: `1px solid ${theme.gray300}`,
    background: theme.white,
    borderRadius: 8,
    padding: "8px 14px",
    cursor: "pointer",
    fontSize: 13,
  },
  btnPrimary: {
    fontFamily: theme.font,
    border: "none",
    background: theme.lime300,
    color: theme.black,
    borderRadius: 8,
    padding: "8px 14px",
    cursor: "pointer",
    fontSize: 13,
    fontWeight: 600,
  },
  btnDanger: {
    fontFamily: theme.font,
    border: "1px solid #E8C4BC",
    background: "#FEF3F0",
    color: "#8B3A2F",
    borderRadius: 8,
    padding: "8px 14px",
    cursor: "pointer",
    fontSize: 13,
    fontWeight: 600,
  },
  grid: {
    display: "grid",
    gridTemplateColumns: "repeat(auto-fit, minmax(320px, 1fr))",
    gap: 16,
    alignItems: "start",
  },
  tableWrap: { overflowX: "auto", minWidth: 0, maxWidth: "100%" },
  table: {
    width: "100%",
    borderCollapse: "collapse",
    fontSize: 13,
  },
  th: {
    textAlign: "left",
    padding: "8px 6px",
    fontSize: 11,
    textTransform: "uppercase",
    opacity: 0.65,
    borderBottom: `1px solid ${theme.gray300}`,
  },
  td: { padding: "8px 6px", verticalAlign: "top" },
  thCheck: { width: 36, textAlign: "center", padding: "8px 6px" },
  tr: {
    cursor: "pointer",
    borderTop: `1px solid ${theme.gray300}`,
  },
  trActive: {
    background: "#F4FAF0",
  },
  typeBadge: {
    background: theme.gray100,
    borderRadius: 6,
    padding: "2px 8px",
    fontSize: 11,
    fontWeight: 600,
    whiteSpace: "nowrap",
  },
  status: { fontSize: 12, opacity: 0.85 },
  itemTitle: { display: "block", fontSize: 13, fontWeight: 600 },
  meta: { fontSize: 12, opacity: 0.7, margin: "4px 0" },
  metaCell: { fontSize: 12, opacity: 0.8, whiteSpace: "nowrap", padding: "8px 6px" },
  inlineOwner: { width: 88, fontSize: 12, padding: "2px 4px", border: `1px solid ${theme.gray300}`, borderRadius: 4 },
  detailSticky: { position: "sticky", top: 12 },
  detail: { display: "grid", gap: 10 },
  detailHead: { display: "grid", gap: 6 },
  badgeRow: { display: "flex", gap: 8, flexWrap: "wrap", alignItems: "center" },
  impactChip: {
    fontSize: 11,
    fontWeight: 600,
    background: theme.lime300,
    borderRadius: 6,
    padding: "2px 8px",
  },
  ctxGrid: {
    display: "grid",
    gap: 10,
    padding: "8px 0",
    borderTop: `1px solid ${theme.gray300}`,
    borderBottom: `1px solid ${theme.gray300}`,
  },
  ctxLabel: { fontSize: 11, fontWeight: 600, textTransform: "uppercase", opacity: 0.6 },
  ctxValue: { fontSize: 13, marginTop: 2 },
  promptText: { margin: "4px 0 0", fontSize: 12, opacity: 0.8, lineHeight: 1.4 },
  actionBlock: {
    background: theme.gray100,
    borderRadius: 8,
    padding: 10,
    fontSize: 13,
    margin: 0,
  },
  quickRow: { display: "flex", gap: 8, flexWrap: "wrap" },
  label: { display: "grid", gap: 4, fontSize: 12, fontWeight: 600 },
  link: { color: theme.green400 },
  error: { color: "#b00020", margin: 0 },
};
