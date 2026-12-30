import { useCallback, useEffect, useState } from "react";
import {
  api,
  type ClusterCatalog,
  type Prompt,
  type RunCoverage,
  type RunEstimate,
  type RunEvent,
  type RunRecord,
  type ScheduleGap,
} from "../../shared/api/api";
import { formatClusterLabel } from "../../shared/clusters";
import { ErrorBanner } from "../../shared/ui/ErrorBanner";
import { theme } from "../../shared/theme";
import { DataTable } from "../../shared/ui/DataTable";

const MODE_LABEL: Record<string, string> = {
  serp: "SERP (AIO + orgánico)",
  llm: "LLM (ChatGPT + Perplexity + Gemini)",
  all: "SERP + LLM",
};

const STATUS_LABEL: Record<string, string> = {
  running: "En curso",
  ok: "Completada",
  partial: "Parcial",
  error: "Error",
  aborted: "Abortada",
  aborted_budget: "Abortada (budget)",
};

function canShowCoverageActions(r: RunRecord): boolean {
  return (
    r.status === "partial" ||
    r.is_partial === true ||
    r.status === "error" ||
    r.status === "aborted"
  );
}

export function RunsPanel() {
  const [clusters, setClusters] = useState<ClusterCatalog[]>([]);
  const [history, setHistory] = useState<RunRecord[]>([]);
  const [activeRun, setActiveRun] = useState<RunRecord | null>(null);
  const [mode, setMode] = useState("all");
  const [scope, setScope] = useState("all");
  const [cluster, setCluster] = useState("");
  const [activePrompts, setActivePrompts] = useState<Prompt[]>([]);
  const [selectedPromptIds, setSelectedPromptIds] = useState<Set<string>>(new Set());
  const [includeHidden, setIncludeHidden] = useState(false);
  const [estimate, setEstimate] = useState<RunEstimate | null>(null);
  const [estimating, setEstimating] = useState(false);
  const [starting, setStarting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [message, setMessage] = useState<string | null>(null);
  const [retryingId, setRetryingId] = useState<string | null>(null);
  const [abortingId, setAbortingId] = useState<string | null>(null);
  const [restartingId, setRestartingId] = useState<string | null>(null);
  const [coverageByRun, setCoverageByRun] = useState<Record<string, RunCoverage>>({});
  const [loadingCoverageId, setLoadingCoverageId] = useState<string | null>(null);
  const [expandedCoverageId, setExpandedCoverageId] = useState<string | null>(null);
  const [errorsByRun, setErrorsByRun] = useState<Record<string, RunRecord["errors"]>>({});
  const [eventsByRun, setEventsByRun] = useState<Record<string, RunEvent[]>>({});
  const [scheduleGaps, setScheduleGaps] = useState<ScheduleGap[]>([]);
  const [loadingGaps, setLoadingGaps] = useState(false);
  const [recoveringKey, setRecoveringKey] = useState<string | null>(null);
  const [gapEstimate, setGapEstimate] = useState<{ key: string; estimate: RunEstimate } | null>(null);

  const load = useCallback(async () => {
    try {
      const [cat, runs, active, running, gapsRes] = await Promise.all([
        api.promptClusters(),
        api.runs({ limit: 15, include_hidden: includeHidden }),
        api.prompts({ status: "active" }),
        api.runActive(),
        api.scheduleGaps({ weeks: 6, months: 3 }).catch(() => null),
      ]);
      setClusters(cat.filter((c) => c.id));
      setHistory(runs);
      setActivePrompts(active);
      setActiveRun(running.in_progress ? running.run : null);
      if (gapsRes) setScheduleGaps(gapsRes.gaps);
      if (!cluster && cat.length) {
        const first = cat.find((c) => c.id);
        if (first) setCluster(first.id);
      }
    } catch (e) {
      setError(e instanceof Error ? e.message : "Error cargando corridas");
    }
  }, [cluster, includeHidden]);

  useEffect(() => {
    void load();
  }, [load]);

  useEffect(() => {
    if (!activeRun?.run_id) return;
    const id = setInterval(async () => {
      try {
        const detail = await api.runDetail(activeRun.run_id);
        setActiveRun(detail);
        setHistory((prev) => {
          const idx = prev.findIndex((h) => h.run_id === detail.run_id);
          if (idx < 0) return prev;
          const next = [...prev];
          next[idx] = { ...next[idx], ...detail };
          return next;
        });
        if (!detail.in_progress) {
          setMessage(`Corrida ${detail.run_id} finalizada: ${STATUS_LABEL[detail.status ?? ""] ?? detail.status}`);
          await load();
        }
      } catch {
        /* ignore poll errors */
      }
    }, 3000);
    return () => clearInterval(id);
  }, [activeRun?.run_id, activeRun?.in_progress, load]);

  function runBody() {
    const promptIds = scope === "prompts" ? [...selectedPromptIds] : undefined;
    return {
      mode,
      scope,
      cluster: scope === "cluster" ? cluster : undefined,
      prompt_ids: promptIds,
    };
  }

  async function handleEstimate() {
    setEstimating(true);
    setError(null);
    setMessage(null);
    setEstimate(null);
    try {
      if (scope === "prompts" && selectedPromptIds.size === 0) {
        throw new Error("Selecciona al menos un prompt");
      }
      const res = await api.runsEstimate(runBody());
      setEstimate(res);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Error estimando");
    } finally {
      setEstimating(false);
    }
  }

  async function handleStart() {
    if (!estimate?.can_start) {
      setError("La corrida supera el presupuesto mensual configurado");
      return;
    }
    const ok = window.confirm(
      `Ejecutar esta corrida?\n\nCoste estimado: $${estimate.cost_estimated_usd.toFixed(2)}\n` +
        `${estimate.n_prompts} prompts · ${estimate.n_serp_calls} SERP · ${estimate.n_llm_calls} LLM`,
    );
    if (!ok) return;
    setStarting(true);
    setError(null);
    setMessage(null);
    try {
      const res = await api.runsStart({ ...runBody(), confirm_cost: true });
      setMessage(`Corrida iniciada: ${res.run_id}`);
      const detail = await api.runDetail(res.run_id);
      setActiveRun(detail);
      setEstimate(null);
      await load();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Error iniciando corrida");
    } finally {
      setStarting(false);
    }
  }

  async function ensureCoverage(runId: string): Promise<RunCoverage | null> {
    if (coverageByRun[runId]) {
      setExpandedCoverageId(runId);
      return coverageByRun[runId];
    }
    setLoadingCoverageId(runId);
    try {
      const [cov, ev] = await Promise.all([
        api.runCoverage(runId),
        api.runEvents(runId).catch(() => ({ events: [] as RunEvent[] })),
      ]);
      setCoverageByRun((prev) => ({ ...prev, [runId]: cov }));
      setEventsByRun((prev) => ({ ...prev, [runId]: ev.events ?? [] }));
      if (cov.errors?.length) {
        setErrorsByRun((prev) => ({ ...prev, [runId]: cov.errors }));
      }
      setExpandedCoverageId(runId);
      return cov;
    } catch (e) {
      setError(e instanceof Error ? e.message : "Error cargando cobertura");
      return null;
    } finally {
      setLoadingCoverageId(null);
    }
  }

  async function loadRunErrors(runId: string) {
    if (errorsByRun[runId]) return;
    try {
      const detail = await api.runDetail(runId);
      setErrorsByRun((prev) => ({ ...prev, [runId]: detail.errors ?? [] }));
    } catch {
      /* ignore */
    }
  }

  async function handleRetryMissing(r: RunRecord) {
    if (retryingId) return;
    setError(null);
    setMessage(null);
    const cov = await ensureCoverage(r.run_id);
    if (!cov) return;
    const missing = cov.missing_count ?? 0;
    if (!missing) {
      setMessage(`Run ${r.run_id}: sin prompts faltantes`);
      return;
    }
    if (cov.permanent_errors_only) {
      setError(
        `Run ${r.run_id}: los faltantes son fallos permanentes (p.ej. model_name inválido). ` +
          `Corrige LLM_CHATGPT_MODEL / LLM_GEMINI_MODEL y vuelve a intentar.`,
      );
      return;
    }
    const serpMissing = cov.missing_serp_prompt_ids?.length ?? 0;
    const llmMissing = cov.missing_llm_prompt_ids?.length ?? 0;
    const llmPairs = cov.missing_llm_pair_count ?? cov.missing_llm_pairs?.length ?? 0;
    const costHint =
      missing > 0
        ? `\nVolumen estimado: ~${serpMissing} SERP + ~${llmPairs || llmMissing} pares LLM (cobertura: ${missing} prompts faltantes).`
        : "";
    const ok = window.confirm(
      `Reintentar ${missing} prompts faltantes de ${r.run_id}?${costHint}\n\nEsto puede generar coste en DataForSEO / LLM.`,
    );
    if (!ok) return;
    setRetryingId(r.run_id);
    try {
      const started = await api.retryMissing(r.run_id);
      setMessage(`Reintento ${started.run_id} (de ${started.source_run_id}): ${started.missing_count} prompts faltantes`);
      setCoverageByRun((prev) => {
        const next = { ...prev };
        delete next[r.run_id];
        return next;
      });
      await load();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Error reintentando");
    } finally {
      setRetryingId(null);
    }
  }

  async function handleAbort(runId: string) {
    if (abortingId) return;
    const ok = window.confirm(
      `Abortar la corrida ${runId}?\n\nSe detendrá el proceso (o se liberará si quedó huérfano).`,
    );
    if (!ok) return;
    setAbortingId(runId);
    setError(null);
    setMessage(null);
    try {
      const res = await api.abortRun(runId);
      setMessage(`Corrida ${runId} abortada (${res.action})`);
      setActiveRun(null);
      await load();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Error abortando");
    } finally {
      setAbortingId(null);
    }
  }

  async function handleRestart(r: RunRecord) {
    if (restartingId || activeRun?.in_progress) return;
    const ok = window.confirm(
      `Reiniciar de 0 la corrida ${r.run_id}?\n\n` +
        `Se abortará si sigue en curso y se lanzará un nuevo run con el mismo alcance.\n` +
        `Los datos del run anterior se conservan (no se borran). Esto genera coste.`,
    );
    if (!ok) return;
    setRestartingId(r.run_id);
    setError(null);
    setMessage(null);
    try {
      const started = await api.restartRun(r.run_id);
      setMessage(`Reinicio ${started.run_id} (de ${started.source_run_id})`);
      const detail = await api.runDetail(started.run_id);
      setActiveRun(detail);
      await load();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Error reiniciando");
    } finally {
      setRestartingId(null);
    }
  }

  async function refreshGaps() {
    setLoadingGaps(true);
    try {
      const res = await api.scheduleGaps({ weeks: 6, months: 3 });
      setScheduleGaps(res.gaps);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Error cargando huecos de schedule");
    } finally {
      setLoadingGaps(false);
    }
  }

  function gapKey(g: ScheduleGap) {
    return `${g.kind}:${g.period}`;
  }

  async function handleEstimateGap(g: ScheduleGap) {
    const key = gapKey(g);
    setError(null);
    try {
      const est = await api.runsEstimate({
        mode: "all",
        scope: "all",
        schedule: g.kind,
        target_period: g.period,
      });
      setGapEstimate({ key, estimate: est });
      setMessage(
        `${g.label}: ${est.n_prompts} prompts · $${est.cost_estimated_usd.toFixed(2)} est. · ID ${est.run_id_preview}`,
      );
    } catch (e) {
      setError(e instanceof Error ? e.message : "Error estimando recuperación");
    }
  }

  async function handleRecoverGap(g: ScheduleGap) {
    const key = gapKey(g);
    if (recoveringKey || activeRun?.in_progress) return;
    setError(null);
    setMessage(null);
    setRecoveringKey(key);
    try {
      if (g.suggested_action === "retry-missing" && g.status !== "missing") {
        const res = await api.retryMissing(g.run_id);
        setMessage(`Recuperación (faltantes) iniciada: ${res.run_id}`);
        const detail = await api.runDetail(res.run_id);
        setActiveRun(detail);
      } else if (g.suggested_action === "restart" && g.status !== "missing") {
        const res = await api.restartRun(g.run_id);
        setMessage(`Reinicio iniciado: ${res.run_id}`);
        const detail = await api.runDetail(res.run_id);
        setActiveRun(detail);
      } else {
        let est = gapEstimate?.key === key ? gapEstimate.estimate : null;
        if (!est) {
          est = await api.runsEstimate({
            mode: "all",
            scope: "all",
            schedule: g.kind,
            target_period: g.period,
          });
          setGapEstimate({ key, estimate: est });
        }
        if (!est.can_start) {
          throw new Error(
            `Supera presupuesto mensual (est. $${est.cost_estimated_usd.toFixed(2)}). Ajusta budget o espera.`,
          );
        }
        const ok = window.confirm(
          `Lanzar ${g.label}?\n\nRun ID: ${est.run_id_preview}\nCoste est.: $${est.cost_estimated_usd.toFixed(2)}\nSERP ${est.n_serp_calls} · LLM ${est.n_llm_calls}`,
        );
        if (!ok) return;
        const res = await api.runsStart({
          mode: "all",
          scope: "all",
          schedule: g.kind,
          target_period: g.period,
          force: true,
          confirm_cost: true,
        });
        setMessage(`Recuperación iniciada: ${res.run_id}`);
        const detail = await api.runDetail(res.run_id);
        setActiveRun(detail);
        setGapEstimate(null);
      }
      await load();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Error en recuperación");
    } finally {
      setRecoveringKey(null);
    }
  }

  return (
    <div style={styles.wrap}>
      {error && (
        <ErrorBanner
          message={error}
          onRetry={() => {
            setError(null);
            void load();
          }}
        />
      )}
      {message && <p style={styles.ok}>{message}</p>}

      <section style={styles.card}>
        <h2 style={styles.h2}>Nueva corrida</h2>
        <p style={styles.help}>
          Estima el coste antes de ejecutar. Las corridas manuales no bloquean el cron automático.
        </p>
        <div style={styles.row}>
          <label style={styles.label}>
            Modo
            <select value={mode} onChange={(e) => setMode(e.target.value)} style={styles.input}>
              <option value="all">SERP + LLM</option>
              <option value="serp">Solo SERP</option>
              <option value="llm">Solo LLM</option>
            </select>
          </label>
          <label style={styles.label}>
            Alcance
            <select value={scope} onChange={(e) => setScope(e.target.value)} style={styles.input}>
              <option value="all">Todos los prompts activos</option>
              <option value="cluster">Por cluster</option>
              <option value="prompts">Prompts concretos</option>
            </select>
          </label>
          {scope === "cluster" && (
            <label style={styles.label}>
              Cluster
              <select value={cluster} onChange={(e) => setCluster(e.target.value)} style={styles.input}>
                {clusters.map((c) => (
                  <option key={c.id} value={c.id}>
                    {formatClusterLabel(c.id, c.label)}
                  </option>
                ))}
              </select>
            </label>
          )}
          {scope === "prompts" && (
            <div style={styles.promptPicker}>
              <p style={styles.help}>
                {selectedPromptIds.size} seleccionados · {activePrompts.length} activos
              </p>
              <div style={styles.promptList}>
                {activePrompts.slice(0, 120).map((p) => (
                  <label key={p.prompt_id} style={styles.promptItem}>
                    <input
                      type="checkbox"
                      checked={selectedPromptIds.has(p.prompt_id)}
                      onChange={(e) => {
                        setSelectedPromptIds((prev) => {
                          const next = new Set(prev);
                          if (e.target.checked) next.add(p.prompt_id);
                          else next.delete(p.prompt_id);
                          return next;
                        });
                      }}
                    />
                    <span style={styles.promptText}>{p.text.slice(0, 80) || p.prompt_id}</span>
                    <span style={styles.promptId} title={p.prompt_id}>
                      {p.prompt_id}
                    </span>
                  </label>
                ))}
              </div>
            </div>
          )}
          <button onClick={handleEstimate} disabled={estimating} style={styles.secondaryBtn}>
            {estimating ? "Calculando…" : "Estimar coste"}
          </button>
          <button
            onClick={handleStart}
            disabled={starting || !estimate || !estimate.can_start || !!activeRun?.in_progress}
            style={styles.primaryBtn}
          >
            {starting ? "Iniciando…" : "Ejecutar"}
          </button>
        </div>

        {estimate && (
          <div style={styles.estimateBox}>
            <p style={{ margin: "0 0 8px", fontWeight: 600 }}>
              {estimate.n_prompts} prompts · {estimate.n_serp_calls} SERP · {estimate.n_llm_calls} LLM ·{" "}
              <strong>${estimate.cost_estimated_usd.toFixed(2)}</strong> estimado
            </p>
            <p style={styles.help}>
              Mes: ${estimate.monthly_spent_usd.toFixed(2)} gastados / ${estimate.monthly_budget_usd.toFixed(0)} budget
              {" · "}
              restante ${estimate.monthly_remaining_usd.toFixed(2)}
            </p>
            <div style={styles.badges}>
              <BudgetBadge ok={estimate.within_monthly_budget} label="Mensual" />
              <BudgetBadge ok={estimate.within_weekly_budget} label="Semanal" />
              <BudgetBadge ok={estimate.within_daily_budget} label="Diario SERP" />
            </div>
            {!estimate.can_start && (
              <p style={styles.error}>Supera el presupuesto mensual. Ajusta MONTHLY_BUDGET_USD o el alcance.</p>
            )}
          </div>
        )}
      </section>

      {activeRun?.in_progress && (
        <section style={styles.card}>
          <h2 style={styles.h2}>Corrida en curso</h2>
          <p style={styles.mono}>{activeRun.run_id}</p>
          <p>
            {MODE_LABEL[activeRun.mode ?? ""] ?? activeRun.mode} ·{" "}
            {Math.round((activeRun.progress ?? 0) * 100)}% · SERP {activeRun.n_serp_calls ?? 0}/
            {activeRun.n_serp_planned ?? "—"} · LLM {activeRun.n_llm_calls ?? 0}/{activeRun.n_llm_planned ?? "—"}
          </p>
          <div style={styles.progressBar}>
            <div style={{ ...styles.progressFill, width: `${Math.round((activeRun.progress ?? 0) * 100)}%` }} />
          </div>
          <div style={{ ...styles.rowActions, marginTop: 12 }}>
            <button
              type="button"
              style={styles.smallBtn}
              disabled={!!abortingId}
              onClick={() => void handleAbort(activeRun.run_id)}
            >
              {abortingId === activeRun.run_id ? "Abortando…" : "Abortar"}
            </button>
          </div>
        </section>
      )}

      <section style={styles.card}>
        <div style={styles.rowBetween}>
          <h2 style={styles.h2}>Recuperación de análisis</h2>
          <button type="button" style={styles.secondaryBtn} disabled={loadingGaps} onClick={() => void refreshGaps()}>
            {loadingGaps ? "Actualizando…" : "Actualizar huecos"}
          </button>
        </div>
        <p style={styles.help}>
          Detecta semanas o meses programados faltantes o fallidos. Puedes estimar el coste y lanzar un backfill con el
          mismo run ID canónico (semanal / mensual primario / fallback).
        </p>
        {scheduleGaps.length === 0 ? (
          <p
            style={styles.help}
            title="Calendario de slots semanales/mensuales programados. Los errores de prompts de una corrida parcial aparecen en la tabla de runs abajo, no aquí."
          >
            Sin huecos de calendario en las últimas semanas/meses revisados.
            {history.some((r) => (r.api_error_count ?? 0) > 0 || r.status === "partial")
              ? " Hay corridas con errores de prompts en la tabla inferior."
              : ""}
          </p>
        ) : (
          <DataTable>
<table className="data-table">
            <thead>
              <tr>
                <th style={styles.th}>Slot</th>
                <th style={styles.th}>Run ID</th>
                <th style={styles.th}>Estado</th>
                <th style={styles.th}>Acción</th>
                <th style={styles.th} />
              </tr>
            </thead>
            <tbody>
              {scheduleGaps.map((g) => {
                const key = gapKey(g);
                const actionLabel =
                  g.suggested_action === "retry-missing"
                    ? "Continuar faltantes"
                    : g.suggested_action === "restart"
                      ? "Reiniciar"
                      : g.suggested_action === "start"
                        ? "Lanzar backfill"
                        : g.suggested_action === "wait"
                          ? "En curso"
                          : "—";
                return (
                  <tr key={key}>
                    <td>{g.label}</td>
                    <td style={styles.mono}>{g.run_id}</td>
                    <td>
                      {STATUS_LABEL[g.status] ?? g.status}
                      {g.api_error_count ? ` · ${g.api_error_count} err` : ""}
                    </td>
                    <td>{actionLabel}</td>
                    <td>
                      <div style={styles.rowActions}>
                        {g.suggested_action === "start" && (
                          <button type="button" style={styles.smallBtn} onClick={() => void handleEstimateGap(g)}>
                            Estimar
                          </button>
                        )}
                        {["start", "retry-missing", "restart"].includes(g.suggested_action) && (
                          <button
                            type="button"
                            style={styles.smallBtn}
                            disabled={!!recoveringKey || !!activeRun?.in_progress}
                            onClick={() => void handleRecoverGap(g)}
                          >
                            {recoveringKey === key ? "Lanzando…" : actionLabel}
                          </button>
                        )}
                      </div>
                      {gapEstimate?.key === key && (
                        <p style={styles.help}>
                          Est. ${gapEstimate.estimate.cost_estimated_usd.toFixed(2)} ·{" "}
                          {gapEstimate.estimate.run_id_preview}
                        </p>
                      )}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
</DataTable>
        )}
      </section>

      <section style={styles.card}>
        <div style={styles.rowBetween}>
          <h2 style={styles.h2}>Historial reciente</h2>
          <label style={styles.labelInline}>
            <input
              type="checkbox"
              checked={includeHidden}
              onChange={(e) => setIncludeHidden(e.target.checked)}
            />
            Mostrar ocultas
          </label>
        </div>
        <DataTable>
<table className="data-table">
          <thead>
            <tr>
              <th style={styles.th}>Run ID</th>
              <th style={styles.th}>Origen</th>
              <th style={styles.th}>Modo</th>
              <th style={styles.th}>Alcance</th>
              <th style={styles.th}>Estado</th>
              <th style={styles.th}>SERP</th>
              <th style={styles.th}>LLM</th>
              <th style={styles.th}>Coste est.</th>
              <th style={styles.th}>Inicio</th>
              <th style={styles.th}></th>
            </tr>
          </thead>
          <tbody>
            {history.map((r) => (
              <tr key={r.run_id} style={r.hidden ? styles.hiddenRow : undefined}>
                <td style={styles.tdMono}>
                  {r.run_id}
                  {r.source_run_id ? (
                    <div style={styles.covHint}>reintento de {r.source_run_id}</div>
                  ) : null}
                </td>
                <td style={styles.td}>{r.origin ?? "desconocido (legacy)"}</td>
                <td style={styles.td}>{r.mode}</td>
                <td style={styles.td}>
                  {r.scope === "cluster"
                    ? r.scope_cluster
                    : r.scope === "prompts"
                      ? "prompts"
                      : r.scope ?? "all"}
                </td>
                <td style={styles.td}>
                  <span style={r.is_partial || r.status === "partial" ? styles.partialBadge : undefined}>
                    {STATUS_LABEL[r.status ?? ""] ?? r.status}
                  </span>
                  {(r.api_error_count ?? 0) > 0 && (
                    <div style={styles.covHint}>
                      {r.api_error_count} error(es)
                      <button
                        type="button"
                        style={styles.linkBtn}
                        onClick={() => void loadRunErrors(r.run_id)}
                      >
                        ver
                      </button>
                    </div>
                  )}
                  {r.error_summary && (
                    <div style={styles.errSummary}>{r.error_summary}</div>
                  )}
                  {r.status_reason && (
                    <div style={styles.covHint}>{r.status_reason}</div>
                  )}
                  {canShowCoverageActions(r) && coverageByRun[r.run_id] && (
                    <div style={styles.covHint}>
                      Faltan {coverageByRun[r.run_id].missing_count ?? 0}
                      {coverageByRun[r.run_id].serp_coverage
                        ? ` · SERP ${coverageByRun[r.run_id].serp_coverage!.done}/${coverageByRun[r.run_id].serp_coverage!.planned}`
                        : ""}
                      {coverageByRun[r.run_id].llm_coverage
                        ? ` · LLM pares ${coverageByRun[r.run_id].llm_coverage!.done}/${coverageByRun[r.run_id].llm_coverage!.planned}`
                        : ""}
                      {coverageByRun[r.run_id].error_aggregates?.length
                        ? ` · ${coverageByRun[r.run_id].error_aggregates!
                            .slice(0, 2)
                            .map(
                              (a) =>
                                `${a.count}× ${[a.dfs_status_code, a.engine, a.error_type]
                                  .filter(Boolean)
                                  .join(" ")}`,
                            )
                            .join(", ")}`
                        : ""}
                    </div>
                  )}
                  {expandedCoverageId === r.run_id && coverageByRun[r.run_id] && (
                    <CoverageDetails
                      cov={coverageByRun[r.run_id]}
                      errors={errorsByRun[r.run_id] ?? coverageByRun[r.run_id].errors}
                      events={eventsByRun[r.run_id]}
                      onClose={() => setExpandedCoverageId(null)}
                    />
                  )}
                  {!!errorsByRun[r.run_id]?.length && expandedCoverageId !== r.run_id ? (
                    <ErrorList errors={errorsByRun[r.run_id]!} />
                  ) : null}
                </td>
                <td className="num">
                  {r.n_serp_calls ?? 0}/{r.n_serp_planned ?? "—"}
                </td>
                <td className="num">
                  {r.n_llm_calls ?? 0}/{r.n_llm_planned ?? "—"}
                </td>
                <td className="num">
                  <div>${(r.cost_estimated_usd ?? 0).toFixed(2)} est.</div>
                  {typeof r.cost_actual_usd === "number" && (
                    <div style={{ fontSize: 11, opacity: 0.7 }}>
                      ${r.cost_actual_usd.toFixed(2)} real
                    </div>
                  )}
                </td>
                <td style={styles.td}>{r.started_at?.replace("T", " ").slice(0, 19) ?? "—"}</td>
                <td style={styles.td}>
                  <div style={styles.rowActions}>
                    {(r.status === "running" || r.in_progress) && (
                      <button
                        type="button"
                        style={styles.smallBtn}
                        disabled={!!abortingId}
                        onClick={() => void handleAbort(r.run_id)}
                      >
                        {abortingId === r.run_id ? "Abortando…" : "Abortar"}
                      </button>
                    )}
                    {canShowCoverageActions(r) && (
                      <>
                        <button
                          type="button"
                          style={styles.smallBtn}
                          disabled={loadingCoverageId === r.run_id}
                          onClick={() => void ensureCoverage(r.run_id)}
                        >
                          {loadingCoverageId === r.run_id ? "Cobertura…" : "Ver cobertura"}
                        </button>
                        <button
                          type="button"
                          style={styles.smallBtn}
                          disabled={!!retryingId || !!activeRun?.in_progress}
                          onClick={() => void handleRetryMissing(r)}
                        >
                          {retryingId === r.run_id ? "Reintentando…" : "Continuar faltantes"}
                        </button>
                        <button
                          type="button"
                          style={styles.smallBtn}
                          disabled={!!restartingId || !!activeRun?.in_progress}
                          onClick={() => void handleRestart(r)}
                        >
                          {restartingId === r.run_id ? "Reiniciando…" : "Reiniciar de 0"}
                        </button>
                      </>
                    )}
                    <button
                      type="button"
                      style={styles.smallBtn}
                      onClick={async () => {
                        try {
                          if (r.hidden) await api.unhideRun(r.run_id);
                          else await api.hideRun(r.run_id);
                          await load();
                        } catch (e) {
                          setError(e instanceof Error ? e.message : "Error actualizando run");
                        }
                      }}
                    >
                      {r.hidden ? "Mostrar" : "Ocultar"}
                    </button>
                  </div>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
</DataTable>
      </section>
    </div>
  );
}

function BudgetBadge({ ok, label }: { ok: boolean; label: string }) {
  return (
    <span
      style={{
        ...styles.badge,
        background: ok ? "#e8f5e9" : "#fff3e0",
        color: ok ? "#1b5e20" : "#e65100",
      }}
    >
      {label}: {ok ? "OK" : "⚠"}
    </span>
  );
}

function aggregateErrorsFromList(
  errors: NonNullable<RunRecord["errors"]>,
): { key: string; label: string; count: number; sample: string }[] {
  const map = new Map<string, { label: string; count: number; sample: string }>();
  for (const e of errors) {
    const code = e.dfs_status_code ?? "";
    const engine = e.engine ?? "—";
    const typ = e.error_type ?? e.phase;
    const key = `${code}|${engine}|${typ}`;
    const label = [code || null, engine !== "—" ? engine : null, typ].filter(Boolean).join(" · ");
    const prev = map.get(key);
    if (prev) {
      prev.count += 1;
    } else {
      map.set(key, {
        label,
        count: 1,
        sample: (e.message ?? "").slice(0, 140),
      });
    }
  }
  return [...map.entries()]
    .map(([key, v]) => ({ key, ...v }))
    .sort((a, b) => b.count - a.count);
}

function collapseEvents(
  events: RunEvent[],
): { key: string; count: number; sample: RunEvent }[] {
  const map = new Map<string, { count: number; sample: RunEvent }>();
  for (const ev of events) {
    const detail = ev.detail ?? {};
    const typ = String(detail.error_type ?? detail.status ?? "");
    const code = String(detail.dfs_status_code ?? "");
    const eng = String(detail.engine ?? "");
    const key = `${ev.event}|${code}|${eng}|${typ}|${String(detail.message ?? "").slice(0, 80)}`;
    const prev = map.get(key);
    if (prev) prev.count += 1;
    else map.set(key, { count: 1, sample: ev });
  }
  return [...map.entries()]
    .map(([key, v]) => ({ key, ...v }))
    .sort((a, b) => b.count - a.count);
}

function ErrorList({ errors }: { errors: NonNullable<RunRecord["errors"]> }) {
  if (!errors.length) return null;
  const agg = aggregateErrorsFromList(errors);
  return (
    <ul style={styles.errList}>
      {agg.slice(0, 12).map((a) => (
        <li key={a.key}>
          <strong>{a.count}×</strong> {a.label}
          {a.sample ? `: ${a.sample}` : ""}
        </li>
      ))}
      {agg.length > 12 && <li>…y {agg.length - 12} grupos más</li>}
    </ul>
  );
}

function CoverageDetails({
  cov,
  errors,
  events,
  onClose,
}: {
  cov: RunCoverage;
  errors?: RunRecord["errors"];
  events?: RunEvent[];
  onClose: () => void;
}) {
  const missing = cov.missing_prompt_ids ?? [];
  const missingPairs = cov.missing_llm_pairs ?? [];
  const aggregates =
    cov.error_aggregates?.length
      ? cov.error_aggregates
      : errors?.length
        ? aggregateErrorsFromList(errors).map((a) => ({
            dfs_status_code: null as number | null,
            engine: null as string | null,
            error_type: a.label,
            count: a.count,
            sample_message: a.sample,
          }))
        : [];
  const collapsed = events?.length ? collapseEvents(events) : [];
  return (
    <div style={styles.covPanel}>
      <div style={styles.rowBetween}>
        <strong style={{ fontSize: 12 }}>Cobertura</strong>
        <button type="button" style={styles.linkBtn} onClick={onClose}>
          cerrar
        </button>
      </div>
      {cov.note && <p style={styles.covHint}>{cov.note}</p>}
      {cov.permanent_errors_only && (
        <p style={styles.covHint}>
          Solo quedan fallos permanentes (p.ej. model_name inválido). Corrige el modelo antes de
          continuar faltantes.
        </p>
      )}
      {!!aggregates.length && (
        <details open>
          <summary style={styles.covHint}>
            Errores agregados ({aggregates.reduce((n, a) => n + (a.count ?? 0), 0)})
          </summary>
          <ul style={styles.errList}>
            {aggregates.slice(0, 15).map((a, i) => (
              <li key={`${a.dfs_status_code ?? ""}-${a.engine ?? ""}-${a.error_type}-${i}`}>
                <strong>{a.count}×</strong>{" "}
                {[a.dfs_status_code, a.engine, a.error_type].filter(Boolean).join(" · ")}
                {a.sample_message ? `: ${String(a.sample_message).slice(0, 120)}` : ""}
              </li>
            ))}
          </ul>
        </details>
      )}
      {!!collapsed.length && (
        <details>
          <summary style={styles.covHint}>Trazas ({events?.length ?? 0})</summary>
          <ul style={styles.errList}>
            {collapsed.slice(0, 20).map((row) => {
              const ev = row.sample;
              return (
                <li key={row.key}>
                  <strong>{row.count}×</strong> <code>{ev.at}</code> {ev.event}
                  {ev.detail?.dfs_status_code ? ` · ${String(ev.detail.dfs_status_code)}` : ""}
                  {ev.detail?.engine ? ` · ${String(ev.detail.engine)}` : ""}
                  {ev.detail?.error_type ? ` · ${String(ev.detail.error_type)}` : ""}
                  {ev.detail?.message ? ` · ${String(ev.detail.message).slice(0, 100)}` : ""}
                </li>
              );
            })}
          </ul>
        </details>
      )}
      {missingPairs.length > 0 && (
        <details open>
          <summary style={styles.covHint}>
            Pares LLM faltantes ({cov.missing_llm_pair_count ?? missingPairs.length})
          </summary>
          <ul style={styles.errList}>
            {missingPairs.slice(0, 40).map((p) => (
              <li key={`${p.prompt_id}-${p.engine}`}>
                <code>{p.prompt_id}</code> / {p.engine}
              </li>
            ))}
            {missingPairs.length > 40 && <li>…y {missingPairs.length - 40} más</li>}
          </ul>
        </details>
      )}
      {missing.length > 0 && (
        <details open={!missingPairs.length}>
          <summary style={styles.covHint}>
            Prompts faltantes ({missing.length})
          </summary>
          <ul style={styles.errList}>
            {missing.slice(0, 40).map((id) => (
              <li key={id}>
                <code>{id}</code>
              </li>
            ))}
            {missing.length > 40 && <li>…y {missing.length - 40} más</li>}
          </ul>
        </details>
      )}
      {!!errors?.length && !aggregates.length && (
        <details open>
          <summary style={styles.covHint}>Errores ({errors.length})</summary>
          <ErrorList errors={errors} />
        </details>
      )}
    </div>
  );
}

const styles: Record<string, React.CSSProperties> = {
  wrap: { display: "grid", gap: 20 },
  card: {
    background: theme.white,
    border: `1px solid ${theme.gray300}`,
    borderRadius: 12,
    padding: 16,
  },
  h2: { marginTop: 0, color: theme.green400, fontSize: 18 },
  rowBetween: { display: "flex", justifyContent: "space-between", alignItems: "center", gap: 12, flexWrap: "wrap" as const },
  labelInline: { display: "flex", gap: 8, alignItems: "center", fontSize: 12 },
  promptPicker: { width: "100%", marginTop: 8 },
  promptList: {
    maxHeight: 220,
    overflowY: "auto" as const,
    border: `1px solid ${theme.gray300}`,
    borderRadius: 8,
    padding: 8,
    display: "grid",
    gap: 4,
  },
  promptItem: { display: "flex", gap: 8, alignItems: "flex-start", fontSize: 12, cursor: "pointer" },
  promptId: {
    fontFamily: "monospace",
    minWidth: 88,
    fontSize: 11,
    opacity: 0.55,
  },
  promptText: { fontWeight: 600, lineHeight: 1.3 },
  hiddenRow: { opacity: 0.55 },
  rowActions: { display: "flex", gap: 6, flexWrap: "wrap" as const },
  partialBadge: {
    display: "inline-block",
    background: "#fdecea",
    color: "#b00020",
    fontWeight: 700,
    fontSize: 12,
    padding: "2px 8px",
    borderRadius: 999,
  },
  covHint: { fontSize: 11, color: "#556", marginTop: 4 },
  errSummary: { fontSize: 11, color: "#b00020", marginTop: 4, maxWidth: 320 },
  errList: {
    margin: "4px 0 0",
    paddingLeft: 16,
    fontSize: 11,
    color: "#445",
    maxHeight: 140,
    overflowY: "auto" as const,
  },
  covPanel: {
    marginTop: 8,
    padding: 8,
    background: theme.gray100,
    borderRadius: 8,
    border: `1px solid ${theme.gray300}`,
  },
  linkBtn: {
    border: "none",
    background: "transparent",
    color: theme.green400,
    fontSize: 11,
    cursor: "pointer",
    textDecoration: "underline",
    padding: "0 4px",
    fontFamily: theme.font,
  },
  smallBtn: {
    border: `1px solid ${theme.gray300}`,
    background: theme.gray100,
    borderRadius: 6,
    padding: "4px 8px",
    fontSize: 11,
    cursor: "pointer",
    fontFamily: theme.font,
  },
  help: { color: "#556", fontSize: 13, margin: "4px 0 12px" },
  row: { display: "flex", gap: 16, flexWrap: "wrap" as const, alignItems: "flex-end" },
  label: { display: "flex", flexDirection: "column" as const, gap: 4, fontSize: 12, color: "#445" },
  input: { padding: "8px 10px", borderRadius: 8, border: `1px solid ${theme.gray300}`, fontSize: 14 },
  primaryBtn: {
    background: theme.green400,
    color: theme.white,
    border: "none",
    borderRadius: 8,
    padding: "10px 16px",
    fontSize: 14,
    fontWeight: 600,
    cursor: "pointer",
  },
  secondaryBtn: {
    background: theme.white,
    color: theme.green400,
    border: `1px solid ${theme.green400}`,
    borderRadius: 8,
    padding: "10px 16px",
    fontSize: 14,
    fontWeight: 600,
    cursor: "pointer",
  },
  estimateBox: {
    marginTop: 16,
    padding: 12,
    background: theme.gray100,
    borderRadius: 8,
  },
  badges: { display: "flex", gap: 8, flexWrap: "wrap" as const },
  badge: { fontSize: 12, padding: "4px 10px", borderRadius: 999 },
  progressBar: {
    height: 8,
    background: theme.gray300,
    borderRadius: 4,
    overflow: "hidden",
  },
  progressFill: { height: "100%", background: theme.lime300, transition: "width 0.3s" },
  table: { width: "100%", borderCollapse: "collapse" as const, fontSize: 13 },
  th: { textAlign: "left" as const, padding: "6px 8px", borderBottom: `2px solid ${theme.gray300}` },
  td: { padding: "6px 8px", borderBottom: `1px solid ${theme.gray100}` },
  tdNum: { padding: "6px 8px", borderBottom: `1px solid ${theme.gray100}`, textAlign: "right" as const },
  tdMono: { padding: "6px 8px", borderBottom: `1px solid ${theme.gray100}`, fontFamily: "monospace", fontSize: 11 },
  mono: { fontFamily: "monospace", fontSize: 12, color: "#445" },
  error: { color: "#b00020", margin: "8px 0 0" },
  ok: { color: theme.green400, fontWeight: 600, margin: "0 0 8px" },
};
