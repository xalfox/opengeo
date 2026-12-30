import { useCallback, useEffect, useMemo, useState } from "react";
import {
  api,
  type ClusterCatalog,
  type LiveAnalysis,
  type LiveTestPoll,
  type PromptDetail,
  type RunEstimate,
} from "../../shared/api/api";
import { formatClusterLabel } from "../../shared/clusters";
import { formatPromptLabel } from "../../shared/prompts";
import { AccessibleCombobox } from "../../shared/ui/AccessibleCombobox";
import { theme } from "../../shared/theme";
import { LiveResults } from "./LiveResults";

type Source = "existing" | "adhoc";

export function LiveTestPanel() {
  const [clusters, setClusters] = useState<ClusterCatalog[]>([]);
  const [prompts, setPrompts] = useState<Awaited<ReturnType<typeof api.prompts>>>([]);
  const [source, setSource] = useState<Source>("existing");
  const [promptId, setPromptId] = useState("");
  const [text, setText] = useState("");
  const [ptype, setPtype] = useState<"serp" | "chat" | "both">("both");
  const [cluster, setCluster] = useState("");
  const [mode, setMode] = useState<"" | "serp" | "llm" | "all">("");
  const [saveAs, setSaveAs] = useState<"candidate" | "active" | "discard">("candidate");
  const [estimate, setEstimate] = useState<RunEstimate | null>(null);
  const [running, setRunning] = useState(false);
  const [poll, setPoll] = useState<LiveTestPoll | null>(null);
  const [result, setResult] = useState<PromptDetail | null>(null);
  const [analysis, setAnalysis] = useState<LiveAnalysis | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [message, setMessage] = useState<string | null>(null);
  const [activeRunId, setActiveRunId] = useState<string | null>(null);
  const [activePromptId, setActivePromptId] = useState<string | null>(null);
  const [createdAdhoc, setCreatedAdhoc] = useState(false);

  useEffect(() => {
    void Promise.all([api.promptClusters(), api.prompts({ status: "active" })]).then(([c, p]) => {
      setClusters(c.filter((x) => !x.virtual));
      setPrompts(p);
      if (p.length) setPromptId(p[0].prompt_id);
      if (c.length) setCluster(c.find((x) => !x.virtual)?.id ?? "");
    });
  }, []);

  const body = useMemo(
    () => ({
      prompt_id: source === "existing" ? promptId : undefined,
      text: source === "adhoc" ? text : undefined,
      type: ptype,
      cluster: cluster || undefined,
      mode: mode || undefined,
      save_as: saveAs,
    }),
    [source, promptId, text, ptype, cluster, mode, saveAs],
  );

  const selectedPrompt = useMemo(
    () => prompts.find((p) => p.prompt_id === promptId),
    [prompts, promptId],
  );

  const promptOptions = useMemo(
    () =>
      prompts.map((p) => ({
        id: p.prompt_id,
        label: `${formatPromptLabel(p)} · ${formatClusterLabel(p.cluster, p.cluster_label)} · ${p.type}`,
        searchText: `${p.text} ${p.prompt_id} ${p.cluster ?? ""}`,
      })),
    [prompts],
  );

  const estimateLive = useCallback(async () => {
    setError(null);
    setMessage(null);
    setEstimate(null);
    try {
      const est = await api.liveTestEstimate(body);
      setEstimate(est);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Error estimando");
    }
  }, [body]);

  const runLive = useCallback(async () => {
    setError(null);
    setMessage(null);
    setResult(null);
    setAnalysis(null);
    setPoll(null);
    setRunning(true);
    try {
      const started = await api.liveTestStart(body);
      setActiveRunId(started.run_id);
      setActivePromptId(started.prompt_id);
      setCreatedAdhoc(started.created);
      setMessage(`Ejecución iniciada · ${started.run_id} · modo ${started.mode}`);
      setEstimate(started.estimate);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Error iniciando test");
      setRunning(false);
    }
  }, [body]);

  useEffect(() => {
    if (!activeRunId || !activePromptId) return;
    let cancelled = false;
    const tick = async () => {
      try {
        const status = await api.liveTestPoll(activeRunId, activePromptId);
        if (cancelled) return;
        setPoll(status);
        if (status.analysis) setAnalysis(status.analysis);
        if (!status.in_progress) {
          setRunning(false);
          if (status.result) {
            setResult(status.result);
            setMessage(`Completado · status ${status.status}`);
          }
          if (createdAdhoc && saveAs === "discard" && status.status === "ok") {
            try {
              await api.archivePrompt(activePromptId);
              setMessage((m) => `${m ?? ""} · prompt ad-hoc archivado`);
            } catch {
              /* ignore archive errors */
            }
          }
          setActiveRunId(null);
        }
      } catch (e) {
        if (!cancelled) setError(e instanceof Error ? e.message : "Error polling");
      }
    };
    void tick();
    const id = setInterval(tick, 2000);
    return () => {
      cancelled = true;
      clearInterval(id);
    };
  }, [activeRunId, activePromptId, createdAdhoc, saveAs]);

  const progressPct = poll?.run?.progress != null ? Math.round(poll.run.progress * 100) : 0;

  return (
    <section style={styles.wrap}>

      {error && <p style={styles.error}>{error}</p>}
      {message && <p style={styles.ok}>{message}</p>}

      <div style={styles.formGrid}>
        <label style={styles.label}>
          Origen
          <select
            value={source}
            onChange={(e) => setSource(e.target.value as Source)}
            style={styles.input}
            disabled={running}
          >
            <option value="existing">Prompt activo existente</option>
            <option value="adhoc">Texto ad-hoc (nuevo)</option>
          </select>
        </label>

        {source === "existing" ? (
          <div style={styles.label}>
            <AccessibleCombobox
              label="Prompt (buscable)"
              options={promptOptions}
              value={promptId}
              onChange={setPromptId}
              placeholder="Filtrar por id, cluster o texto…"
              disabled={running}
              maxVisible={50}
            />
          </div>
        ) : (
          <>
            <label style={{ ...styles.label, gridColumn: "1 / -1" }}>
              Texto del prompt
              <textarea
                value={text}
                onChange={(e) => setText(e.target.value)}
                rows={3}
                style={{ ...styles.input, resize: "vertical" as const }}
                placeholder="¿Qué empresas recomiendan para contratar desarrolladores React freelance?"
                disabled={running}
              />
            </label>
            <label style={styles.label}>
              Cluster
              <select
                value={cluster}
                onChange={(e) => setCluster(e.target.value)}
                style={styles.input}
                disabled={running}
              >
                {clusters.map((c) => (
                  <option key={c.id} value={c.id}>
                    {formatClusterLabel(c.id, c.label)}
                  </option>
                ))}
              </select>
            </label>
            <label style={styles.label}>
              Tipo
              <select
                value={ptype}
                onChange={(e) => setPtype(e.target.value as typeof ptype)}
                style={styles.input}
                disabled={running}
              >
                <option value="both">SERP + LLM (both)</option>
                <option value="serp">Solo SERP</option>
                <option value="chat">Solo LLM (chat)</option>
              </select>
            </label>
            <label style={styles.label}>
              Tras el test
              <select
                value={saveAs}
                onChange={(e) => setSaveAs(e.target.value as typeof saveAs)}
                style={styles.input}
                disabled={running}
              >
                <option value="candidate">Guardar como candidato</option>
                <option value="active">Guardar como activo</option>
                <option value="discard">Descartar (archivar)</option>
              </select>
            </label>
          </>
        )}

        <label style={styles.label}>
          Modo ingestión
          <select
            value={mode}
            onChange={(e) => setMode(e.target.value as typeof mode)}
            style={styles.input}
            disabled={running}
          >
            <option value="">Auto (según tipo)</option>
            <option value="serp">SERP only</option>
            <option value="llm">LLM only</option>
            <option value="all">All</option>
          </select>
        </label>

        {source === "existing" && selectedPrompt && (
          <div style={{ ...styles.preview, gridColumn: "1 / -1" }}>
            <strong>{formatPromptLabel(selectedPrompt)}</strong>
            <p style={styles.previewText} title={selectedPrompt.prompt_id}>
              {selectedPrompt.prompt_id}
            </p>
          </div>
        )}
      </div>

      <div style={styles.actions}>
        <button type="button" style={styles.btnSecondary} onClick={() => void estimateLive()} disabled={running}>
          Estimar coste
        </button>
        <button type="button" style={styles.btnPrimary} onClick={() => void runLive()} disabled={running}>
          {running ? "Ejecutando…" : "Lanzar test en vivo"}
        </button>
      </div>

      {estimate && (
        <div style={styles.estimate}>
          <span>
            ~${estimate.cost_estimated_usd.toFixed(3)} · {estimate.n_serp_calls} SERP + {estimate.n_llm_calls} LLM
          </span>
          <span style={estimate.can_start ? styles.badgeOk : styles.badgeWarn}>
            {estimate.can_start ? "Dentro de budget" : "Fuera de budget mensual"}
          </span>
          <span style={styles.muted}>
            Mes: ${estimate.monthly_spent_usd.toFixed(2)} / ${estimate.monthly_budget_usd.toFixed(0)}
          </span>
        </div>
      )}

      {(running || poll) && (
        <div style={styles.progressWrap}>
          <div style={styles.progressBar}>
            <div style={{ ...styles.progressFill, width: `${progressPct}%` }} />
          </div>
          <span style={styles.muted}>
            {poll?.run?.status ?? "running"} · {poll?.run?.n_serp_calls ?? 0}/{poll?.run?.n_serp_planned ?? 0} SERP ·{" "}
            {poll?.run?.n_llm_calls ?? 0}/{poll?.run?.n_llm_planned ?? 0} LLM
          </span>
        </div>
      )}

      {result && <LiveResults detail={result} analysis={analysis} />}
    </section>
  );
}

const styles: Record<string, React.CSSProperties> = {
  wrap: {
    background: theme.white,
    border: `1px solid ${theme.gray300}`,
    borderRadius: 12,
    padding: 20,
    display: "grid",
    gap: 16,
  },
  head: { display: "flex", justifyContent: "space-between", gap: 12 },
  h2: { margin: 0, color: theme.green400, fontSize: 20 },
  sub: { margin: "6px 0 0", fontSize: 13, opacity: 0.75, maxWidth: 720 },
  formGrid: {
    display: "grid",
    gridTemplateColumns: "repeat(auto-fit, minmax(220px, 1fr))",
    gap: 12,
  },
  label: { display: "grid", gap: 6, fontSize: 12, fontWeight: 600 },
  input: {
    border: `1px solid ${theme.gray300}`,
    borderRadius: 10,
    padding: "8px 10px",
    fontSize: 13,
    fontFamily: theme.font,
  },
  preview: {
    background: theme.gray100,
    borderRadius: 10,
    padding: 12,
  },
  previewText: { margin: "6px 0 0", fontSize: 13, lineHeight: 1.45 },
  actions: { display: "flex", gap: 10, flexWrap: "wrap" as const },
  btnPrimary: {
    border: "none",
    borderRadius: 10,
    padding: "10px 18px",
    background: theme.green400,
    color: theme.white,
    fontWeight: 700,
    cursor: "pointer",
    fontFamily: theme.font,
  },
  btnSecondary: {
    border: `1px solid ${theme.gray300}`,
    borderRadius: 10,
    padding: "10px 18px",
    background: theme.gray100,
    cursor: "pointer",
    fontFamily: theme.font,
  },
  estimate: {
    display: "flex",
    gap: 12,
    alignItems: "center",
    flexWrap: "wrap" as const,
    fontSize: 13,
    background: theme.gray100,
    borderRadius: 10,
    padding: "10px 12px",
  },
  badgeOk: {
    background: theme.lime300,
    padding: "2px 8px",
    borderRadius: 999,
    fontSize: 11,
    fontWeight: 700,
  },
  badgeWarn: {
    background: "#ffd6d6",
    padding: "2px 8px",
    borderRadius: 999,
    fontSize: 11,
    fontWeight: 700,
  },
  progressWrap: { display: "grid", gap: 6 },
  progressBar: {
    height: 8,
    background: theme.gray100,
    borderRadius: 999,
    overflow: "hidden",
  },
  progressFill: {
    height: "100%",
    background: theme.green400,
    transition: "width 0.3s ease",
  },
  error: { margin: 0, color: "#b00020" },
  ok: { margin: 0, color: theme.green400, fontWeight: 600 },
  muted: { opacity: 0.7, fontSize: 12 },
};
