import { useCallback, useEffect, useMemo, useRef, useState, type CSSProperties } from "react";
import {
  api,
  type CandidatePair,
  type ClusterCatalog,
  type MetricImpact,
  type Prompt,
  type ResearchCandidate,
  type ResearchDiscoverResult,
  type ResearchLandscape,
  type ResearchPromptSuggestion,
  type ResearchSessionSummary,
  type UnitCosts,
} from "../../shared/api/api";
import {
  DEFAULT_UNITS,
  KeywordsTable,
  LandscapePanel,
  ProcessSteps,
  CandidatesInbox,
  RawDrawer,
  SourceChips,
  TrackPromptsTable,
  executeCostUsd,
  formatMetricImpact,
  formatUsd,
  pairHalves,
  pairPromptIds,
  proposalKey,
} from "./researchBits";
import { formatClusterLabel, isVirtualCluster, UNCLUSTERED_ID, UNCLUSTERED_LABEL } from "../../shared/clusters";
import { ClusterManager } from "./ClusterManager";
import { theme } from "../../shared/theme";
import { DataTable } from "../../shared/ui/DataTable";
import { SavedViewsBar } from "../../shared/ui/SavedViewsBar";
import { getActiveMarket } from "../../shared/api/api";

const TYPE_LABEL: Record<string, string> = {
  serp: "SERP",
  chat: "LLM",
  both: "SERP+LLM",
};

const PHASE_LABEL: Record<string, string> = {
  starting: "Iniciando",
  labs: "Labs",
  mentions: "Mentions",
  serp: "SERP",
  enrich: "Enriqueciendo",
  deep_serp: "Deep SERP",
  reverse: "Prompts",
  save: "Guardando",
  generate: "Generando",
  done: "Listo",
  preview: "Preview",
  aborted: "Cancelado",
  error: "Error",
};

function applySessionToState(
  full: ResearchDiscoverResult,
  setters: {
    setResearchSessionId: (v: string | null) => void;
    setResearchSeed: (v: string | null) => void;
    setResearchCandidates: (v: ResearchCandidate[]) => void;
    setLandscape: (v: ResearchLandscape | null) => void;
    setPromptSuggestions: (v: ResearchPromptSuggestion[]) => void;
    setSourceCounts: (v: Record<string, number> | null) => void;
    setDiscoverCost: (v: number | null) => void;
    setJobPhase: (v: string | null) => void;
    setJobProgress: (v: number) => void;
    setJobKind: (v: string | null) => void;
    setJobError: (v: string | null) => void;
  },
  opts?: { preselect?: boolean },
) {
  setters.setResearchSessionId(full.session_id);
  setters.setResearchSeed(full.seed ?? full.seed_keyword ?? null);
  setters.setResearchCandidates(full.candidates ?? []);
  setters.setLandscape(full.landscape ?? null);
  setters.setPromptSuggestions(full.prompt_suggestions ?? []);
  setters.setSourceCounts(full.source_counts ?? null);
  setters.setDiscoverCost(full.cost_usd ?? null);
  setters.setJobPhase(full.phase ?? null);
  setters.setJobProgress(full.progress ?? (full.in_progress ? 0 : 1));
  setters.setJobKind(full.job_kind ?? null);
  setters.setJobError(full.error_summary ?? null);
  return {
    keywords: full.candidates ?? [],
    proposals: full.prompt_suggestions ?? [],
    domains: full.landscape?.competitor_domains ?? [],
    preselect: opts?.preselect ?? false,
  };
}

export function PromptsPanel() {
  const [clusters, setClusters] = useState<ClusterCatalog[]>([]);
  const [sentimentNote, setSentimentNote] = useState("");
  const [active, setActive] = useState<Prompt[]>([]);
  const [activeTotal, setActiveTotal] = useState(0);
  const [activeOffset, setActiveOffset] = useState(0);
  const [pairs, setPairs] = useState<CandidatePair[]>([]);
  const [unitCosts, setUnitCosts] = useState<UnitCosts>(DEFAULT_UNITS);
  const [inboxQuery, setInboxQuery] = useState("");
  const [inboxCluster, setInboxCluster] = useState("");
  const [inboxSession, setInboxSession] = useState("");
  const [inboxRec, setInboxRec] = useState("");
  const [inboxSort, setInboxSort] = useState<"ai" | "google" | "recent">("ai");
  const [highlightSession, setHighlightSession] = useState<string | null>(null);
  const [clusterFilter, setClusterFilter] = useState("");
  const [typeFilter, setTypeFilter] = useState("");
  const [listStatus, setListStatus] = useState<"active" | "archived">("active");
  const [typeCounts, setTypeCounts] = useState<Record<string, number>>({});
  const [archivedTotal, setArchivedTotal] = useState(0);
  const [selectedIds, setSelectedIds] = useState<Set<string>>(new Set());
  const [selectedCandidateIds, setSelectedCandidateIds] = useState<Set<string>>(new Set());
  const [bulkType, setBulkType] = useState("both");
  const [editingId, setEditingId] = useState<string | null>(null);
  const [editDraft, setEditDraft] = useState<{
    text: string;
    type: string;
    cluster: string | null;
  } | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [genCluster, setGenCluster] = useState("");
  const [seedKeyword, setSeedKeyword] = useState("");
  const [discoverLimit, setDiscoverLimit] = useState(50);
  const [deepSerp, setDeepSerp] = useState(false);
  const [jobRunning, setJobRunning] = useState(false);
  const [jobPhase, setJobPhase] = useState<string | null>(null);
  const [jobProgress, setJobProgress] = useState(0);
  const [jobKind, setJobKind] = useState<string | null>(null);
  const [jobError, setJobError] = useState<string | null>(null);
  const [researchSessionId, setResearchSessionId] = useState<string | null>(null);
  const [sessionPinned, setSessionPinned] = useState(false);
  const [researchSeed, setResearchSeed] = useState<string | null>(null);
  const [researchCandidates, setResearchCandidates] = useState<ResearchCandidate[]>([]);
  const [landscape, setLandscape] = useState<ResearchLandscape | null>(null);
  const [promptSuggestions, setPromptSuggestions] = useState<ResearchPromptSuggestion[]>([]);
  const [sourceCounts, setSourceCounts] = useState<Record<string, number> | null>(null);
  const [selectedKeywords, setSelectedKeywords] = useState<Set<string>>(new Set());
  const [selectedProposals, setSelectedProposals] = useState<Set<string>>(new Set());
  const [selectedCompetitorDomains, setSelectedCompetitorDomains] = useState<Set<string>>(new Set());
  const [discoverCost, setDiscoverCost] = useState<number | null>(null);
  const [sessionList, setSessionList] = useState<ResearchSessionSummary[]>([]);
  const [manualKeyword, setManualKeyword] = useState("");
  const [manualPrompt, setManualPrompt] = useState("");
  const [message, setMessage] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const pollRef = useRef<ReturnType<typeof setInterval> | null>(null);
  const inboxRef = useRef<HTMLElement | null>(null);

  const sessionSetters = useMemo(
    () => ({
      setResearchSessionId,
      setResearchSeed,
      setResearchCandidates,
      setLandscape,
      setPromptSuggestions,
      setSourceCounts,
      setDiscoverCost,
      setJobPhase,
      setJobProgress,
      setJobKind,
      setJobError,
    }),
    [],
  );

  const load = useCallback(async () => {
    try {
      const cat = await api.promptClusters();
      setClusters(cat);
      if (!genCluster && cat.length) {
        const firstReal = cat.find((c) => c.id) ?? cat[0];
        setGenCluster(firstReal?.id ?? "");
      }
    } catch (e) {
      setError(e instanceof Error ? e.message : "Error cargando clusters");
    }
    try {
      const act = await api.promptsPage({
        status: listStatus,
        type: typeFilter || undefined,
        cluster: clusterFilter || undefined,
        limit: 100,
        offset: activeOffset,
      });
      setActive(act.items ?? []);
      setActiveTotal(act.total ?? 0);
      if (act.by_type) setTypeCounts(act.by_type);
      if (typeof act.archived === "number") setArchivedTotal(act.archived);
    } catch (e) {
      setActive([]);
      setError(e instanceof Error ? e.message : "Error cargando prompts activos");
    }
    try {
      const cand = await api.candidates();
      setPairs(cand.pairs ?? []);
      if (cand.unit_costs) setUnitCosts(cand.unit_costs);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Error cargando candidatos");
    }
  }, [genCluster, activeOffset, listStatus, typeFilter, clusterFilter]);

  const loadSessionList = useCallback(async (clusterId: string) => {
    if (!clusterId) {
      setSessionList([]);
      return;
    }
    try {
      const sessions = await api.researchSessions(clusterId);
      setSessionList(sessions);
    } catch {
      setSessionList([]);
    }
  }, []);

  const stopPolling = useCallback(() => {
    if (pollRef.current) {
      clearInterval(pollRef.current);
      pollRef.current = null;
    }
  }, []);

  const applyFullSession = useCallback(
    (full: ResearchDiscoverResult, opts?: { preselect?: boolean }) => {
      const meta = applySessionToState(full, sessionSetters, opts);
      if (opts?.preselect) {
        setSelectedKeywords(new Set(meta.keywords.slice(0, 10).map((c) => c.keyword)));
        setSelectedProposals(
          new Set(
            meta.proposals
              .filter((p) => p.kind === "proposed" && !p.duplicate_of)
              .slice(0, 5)
              .map(proposalKey),
          ),
        );
        setSelectedCompetitorDomains(new Set(meta.domains.slice(0, 5)));
      }
      setJobRunning(Boolean(full.in_progress));
      setSessionPinned(true);
    },
    [sessionSetters],
  );

  const startPolling = useCallback(
    (sessionId: string, onDone?: (full: ResearchDiscoverResult) => void) => {
      stopPolling();
      setJobRunning(true);
      const tick = async () => {
        try {
          const full = await api.researchSession(sessionId);
          applyFullSession(full);
          if (!full.in_progress) {
            stopPolling();
            setJobRunning(false);
            onDone?.(full);
            void loadSessionList(genCluster);
            if (full.job_kind === "generate" || full.status === "ok") {
              await load();
            }
            if (full.status === "error") {
              setError(full.error_summary || "Investigación fallida");
            } else if (full.status === "aborted") {
              setMessage("Job cancelado");
            } else if (full.job_kind === "generate") {
              const created = (full as ResearchDiscoverResult).session_id;
              setHighlightSession(created);
              setInboxSession(created);
              setMessage("Alta hecha. Los pares nuevos están en Candidatos pendientes. Aún no entran en los indicadores.");
              inboxRef.current?.scrollIntoView({ behavior: "smooth", block: "start" });
            } else {
              setMessage(
                `Investigación lista: ${(full.candidates ?? []).length} keywords · ${(full.prompt_suggestions ?? []).length} prompts` +
                  (full.cost_usd != null ? ` ($${Number(full.cost_usd).toFixed(3)})` : ""),
              );
            }
          }
        } catch (e) {
          stopPolling();
          setJobRunning(false);
          setError(e instanceof Error ? e.message : "Error consultando sesión");
        }
      };
      void tick();
      pollRef.current = setInterval(() => void tick(), 2000);
    },
    [applyFullSession, genCluster, load, loadSessionList, stopPolling],
  );

  const restoreLatestSession = useCallback(
    async (clusterId: string) => {
      if (!clusterId || sessionPinned || jobRunning) return;
      try {
        const sessions = await api.researchSessions(clusterId);
        setSessionList(sessions);
        const latest = sessions.find((s) => (s.status || "ok") !== "running") ?? sessions[0];
        if (!latest) return;
        const full = await api.researchSession(latest.session_id);
        applyFullSession(full, { preselect: true });
        if (full.in_progress) startPolling(full.session_id);
      } catch {
        /* no persisted session */
      }
    },
    [applyFullSession, jobRunning, sessionPinned, startPolling],
  );

  useEffect(() => {
    void load();
  }, [load]);

  useEffect(() => {
    void api
      .sentiment()
      .then((res) => setSentimentNote(res.classified ? `${res.classified} menciones clasificadas` : ""))
      .catch(() => setSentimentNote(""));
  }, []);

  useEffect(() => {
    if (genCluster && !sessionPinned && !researchSessionId && !jobRunning) {
      void restoreLatestSession(genCluster);
    }
    if (genCluster) void loadSessionList(genCluster);
  }, [genCluster, researchSessionId, sessionPinned, jobRunning, restoreLatestSession, loadSessionList]);

  useEffect(() => () => stopPolling(), [stopPolling]);

  const persistPreview = useCallback(
    async (nextKeywords: ResearchCandidate[], nextPrompts: ResearchPromptSuggestion[]) => {
      if (!researchSessionId || jobRunning) return;
      try {
        const res = await api.researchPatchPreview(researchSessionId, {
          candidates: nextKeywords,
          prompt_suggestions: nextPrompts,
        });
        applyFullSession(res.session);
      } catch (e) {
        setError(e instanceof Error ? e.message : "Error guardando preview");
      }
    },
    [applyFullSession, jobRunning, researchSessionId],
  );

  const filteredActive = active;

  const filteredPairs = useMemo(() => {
    const q = inboxQuery.trim().toLowerCase();
    const rows = pairs.filter((pair) => {
      if (inboxCluster) {
        const cluster = pair.chat?.cluster || pair.serp?.cluster || "";
        if (cluster !== inboxCluster) return false;
      }
      if (inboxSession === "__none__") {
        if (pair.research_session_id) return false;
      } else if (inboxSession && pair.research_session_id !== inboxSession) {
        return false;
      }
      if (inboxRec && pair.recommendation !== inboxRec) return false;
      if (q) {
        const blob = pairHalves(pair)
          .map((row) => `${row.text} ${row.source_keyword ?? ""}`)
          .join(" ")
          .toLowerCase();
        if (!blob.includes(q) && !(pair.seed_keyword || "").toLowerCase().includes(q)) return false;
      }
      return true;
    });
    const volume = (pair: CandidatePair, key: "ai_search_volume" | "google_search_volume") =>
      Math.max(...pairHalves(pair).map((row) => Number(row[key] ?? 0)), 0);
    rows.sort((a, b) => {
      if (inboxSort === "google") return volume(b, "google_search_volume") - volume(a, "google_search_volume");
      if (inboxSort === "recent") return pairPromptIds(b).join("").localeCompare(pairPromptIds(a).join(""));
      return volume(b, "ai_search_volume") - volume(a, "ai_search_volume");
    });
    return rows;
  }, [pairs, inboxQuery, inboxCluster, inboxSession, inboxRec, inboxSort]);

  const allVisibleSelected =
    filteredActive.length > 0 && filteredActive.every((p) => selectedIds.has(p.prompt_id));

  function toggleSelect(id: string, checked: boolean) {
    setSelectedIds((prev) => {
      const next = new Set(prev);
      if (checked) next.add(id);
      else next.delete(id);
      return next;
    });
  }

  function toggleSelectVisible(checked: boolean) {
    setSelectedIds((prev) => {
      const next = new Set(prev);
      for (const p of filteredActive) {
        if (checked) next.add(p.prompt_id);
        else next.delete(p.prompt_id);
      }
      return next;
    });
  }

  function startEdit(p: Prompt) {
    setEditingId(p.prompt_id);
    setEditDraft({
      text: p.text,
      type: p.type,
      cluster: p.cluster || null,
    });
  }

  function cancelEdit() {
    setEditingId(null);
    setEditDraft(null);
  }

  async function saveEdit(promptId: string) {
    if (!editDraft) return;
    if (editDraft.text.trim().length < 3) {
      setError("El texto es demasiado corto");
      return;
    }
    await withBusy(promptId, async () => {
      await api.updatePrompt(promptId, {
        text: editDraft.text.trim(),
        type: editDraft.type,
        cluster: editDraft.cluster,
      });
      setMessage(`Prompt ${promptId} actualizado`);
      cancelEdit();
    });
  }

  async function applyBulkType() {
    const ids = Array.from(selectedIds);
    if (!ids.length) {
      setError("Selecciona al menos un prompt");
      return;
    }
    setBusy("__bulk__");
    setError(null);
    setMessage(null);
    try {
      const res = await api.bulkPromptType(ids, bulkType);
      setMessage(
        `Tipo → ${TYPE_LABEL[bulkType] ?? bulkType}: ${res.updated} actualizados` +
          (res.missing.length ? ` · ${res.missing.length} no encontrados` : ""),
      );
      setSelectedIds(new Set());
      await load();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Error");
    } finally {
      setBusy(null);
    }
  }
  async function askImpact(ids: string[], headline: string, known?: MetricImpact) {
    const impact = known ?? (await api.metricImpact(ids)).metric_impact;
    const costLine = `Coste de la próxima semanal ${formatUsd(impact.next_weekly.cost_delta_usd)}.`;
    return window.confirm(`${headline}\n${costLine}\n\nEfecto en indicadores\n${formatMetricImpact(impact)}`);
  }

  async function promoteIds(ids: string[], execute: boolean, known?: MetricImpact) {
    if (!ids.length) {
      setError("Selecciona al menos un candidato");
      return;
    }
    const headline = execute
      ? `Promover y ejecutar ${ids.length} prompt(s). Si cancelas, no se promueve nada.`
      : `Promover ${ids.length} prompt(s). No se ejecuta nada.`;
    if (!(await askImpact(ids, headline, known))) return;
    await api.bulkPromptStatus(ids, "active");
    if (!execute) {
      setMessage(`Promovidos ${ids.length}. El catálogo activo sube ya; las tasas esperan a la próxima semanal.`);
      setSelectedCandidateIds(new Set());
      return;
    }
    const runIds: string[] = [];
    const failed: string[] = [];
    for (const id of ids) {
      try {
        const exec = await api.executePrompt(id, true);
        if (exec.run_id) runIds.push(`${id} → ${exec.run_id}`);
      } catch (e) {
        failed.push(`${id} quedó activo sin ejecución (${e instanceof Error ? e.message : "error"})`);
      }
    }
    setMessage(
      [`Ejecuciones: ${runIds.join(", ") || "ninguna"}`, failed.join(" · ")].filter(Boolean).join(". "),
    );
    setSelectedCandidateIds(new Set());
  }

  async function withBusy(id: string, fn: () => Promise<unknown>) {
    setBusy(id);
    setError(null);
    setMessage(null);
    try {
      await fn();
      await load();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Error");
    } finally {
      setBusy(null);
    }
  }

  async function handleDiscover() {
    const seed = seedKeyword.trim();
    if (seed.length < 3) {
      setError("La keyword semilla debe tener al menos 3 caracteres");
      return;
    }
    setError(null);
    setMessage(null);
    setJobError(null);
    setResearchCandidates([]);
    setLandscape(null);
    setPromptSuggestions([]);
    setSourceCounts(null);
    setSelectedKeywords(new Set());
    setSelectedProposals(new Set());
    setSelectedCompetitorDomains(new Set());
    setDiscoverCost(null);
    try {
      const res = await api.researchDiscover({
        seed,
        cluster: genCluster,
        limit: discoverLimit,
        deep_serp: deepSerp,
      });
      setResearchSessionId(res.session_id);
      setResearchSeed(res.seed ?? seed);
      setSessionPinned(true);
      setJobKind("discover");
      setJobPhase("starting");
      setJobProgress(0);
      startPolling(res.session_id, (full) => {
        applyFullSession(full, { preselect: true });
      });
    } catch (e) {
      setJobRunning(false);
      setError(e instanceof Error ? e.message : "Error investigando");
    }
  }

  async function handleGenerateSelected() {
    if (!researchSessionId) {
      setError("No hay sesión de investigación");
      return;
    }
    const props = promptSuggestions.filter((p) => selectedProposals.has(proposalKey(p)));
    if (selectedKeywords.size === 0 && props.length === 0) {
      setError("Selecciona al menos una keyword o propuesta de prompt");
      return;
    }
    setError(null);
    setMessage(null);
    setJobError(null);
    try {
      const res = await api.researchGenerate({
        session_id: researchSessionId,
        cluster: genCluster,
        keywords: Array.from(selectedKeywords),
        proposals: props,
      });
      setJobKind("generate");
      setJobPhase("generate");
      setJobProgress(0);
      startPolling(res.session_id);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Error generando");
    }
  }

  async function handleAbortJob() {
    if (!researchSessionId) return;
    try {
      await api.researchAbort(researchSessionId);
      stopPolling();
      setJobRunning(false);
      const full = await api.researchSession(researchSessionId);
      applyFullSession(full);
      setMessage("Cancelación solicitada");
    } catch (e) {
      setError(e instanceof Error ? e.message : "Error cancelando");
    }
  }

  async function handleLoadSession(sessionId: string) {
    setError(null);
    try {
      const full = await api.researchSession(sessionId);
      applyFullSession(full, { preselect: true });
      if (full.in_progress) startPolling(full.session_id);
      else stopPolling();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Error cargando sesión");
    }
  }

  async function handleConfirmCompetitors() {
    if (!researchSessionId || selectedCompetitorDomains.size === 0) {
      setError("Selecciona dominios del landscape");
      return;
    }
    setBusy("__comp__");
    setError(null);
    try {
      const res = await api.researchCompetitorsConfirm({
        session_id: researchSessionId,
        domains: Array.from(selectedCompetitorDomains),
        status: "discovered",
      });
      setMessage(`Competidores añadidos al inbox: ${res.count} (${res.saved.join(", ")})`);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Error guardando competidores");
    } finally {
      setBusy(null);
    }
  }

  function toggleKeyword(keyword: string) {
    setSelectedKeywords((prev) => {
      const next = new Set(prev);
      if (next.has(keyword)) next.delete(keyword);
      else next.add(keyword);
      return next;
    });
  }

  function toggleAllKeywords(checked: boolean) {
    if (checked) {
      setSelectedKeywords(new Set(researchCandidates.map((c) => c.keyword)));
    } else {
      setSelectedKeywords(new Set());
    }
  }

  function toggleProposal(key: string) {
    setSelectedProposals((prev) => {
      const next = new Set(prev);
      if (next.has(key)) next.delete(key);
      else next.add(key);
      return next;
    });
  }

  function toggleAllProposals(checked: boolean) {
    const selectable = promptSuggestions.filter((p) => p.kind === "proposed");
    if (checked) {
      setSelectedProposals(new Set(selectable.map(proposalKey)));
    } else {
      setSelectedProposals(new Set());
    }
  }

  function toggleDomain(domain: string) {
    setSelectedCompetitorDomains((prev) => {
      const next = new Set(prev);
      if (next.has(domain)) next.delete(domain);
      else next.add(domain);
      return next;
    });
  }

  async function removeSelectedFromPreview() {
    const nextKeywords = researchCandidates.filter((c) => !selectedKeywords.has(c.keyword));
    const nextPrompts = promptSuggestions.filter((p) => {
      if (p.kind === "catalog") return true;
      return !selectedProposals.has(proposalKey(p));
    });
    setResearchCandidates(nextKeywords);
    setPromptSuggestions(nextPrompts);
    setSelectedKeywords(new Set());
    setSelectedProposals(new Set());
    await persistPreview(nextKeywords, nextPrompts);
  }

  async function removeKeywordRow(keyword: string) {
    const nextKeywords = researchCandidates.filter((c) => c.keyword !== keyword);
    setResearchCandidates(nextKeywords);
    setSelectedKeywords((prev) => {
      const next = new Set(prev);
      next.delete(keyword);
      return next;
    });
    await persistPreview(nextKeywords, promptSuggestions);
  }

  async function removeProposalRow(key: string) {
    const nextPrompts = promptSuggestions.filter((p) => proposalKey(p) !== key);
    setPromptSuggestions(nextPrompts);
    setSelectedProposals((prev) => {
      const next = new Set(prev);
      next.delete(key);
      return next;
    });
    await persistPreview(researchCandidates, nextPrompts);
  }

  async function addManualKeyword() {
    const kw = manualKeyword.trim();
    if (kw.length < 2) {
      setError("Keyword demasiado corta");
      return;
    }
    if (researchCandidates.some((c) => c.keyword.toLowerCase() === kw.toLowerCase())) {
      setError("Keyword ya está en el preview");
      return;
    }
    const row: ResearchCandidate = {
      keyword: kw,
      google_volume: 0,
      ai_volume: 0,
      relevance: 1,
      score: 0.25,
      sources: ["manual"],
      sample_questions: [],
    };
    const next = [row, ...researchCandidates];
    setResearchCandidates(next);
    setSelectedKeywords((prev) => new Set(prev).add(kw));
    setManualKeyword("");
    await persistPreview(next, promptSuggestions);
  }

  async function addManualPrompt() {
    const text = manualPrompt.trim();
    if (text.length < 3) {
      setError("Prompt demasiado corto");
      return;
    }
    const row: ResearchPromptSuggestion = {
      kind: "proposed",
      role: "related",
      text,
      chat: text,
      serp: text,
      score: 0.5,
      rationale: "Añadido manualmente",
      status: "proposed",
      source_keyword: researchSeed,
      recommendation: "review",
      recommendation_reason: "Añadido manualmente",
    };
    const next = [row, ...promptSuggestions];
    setPromptSuggestions(next);
    setSelectedProposals((prev) => new Set(prev).add(proposalKey(row)));
    setManualPrompt("");
    await persistPreview(researchCandidates, next);
  }

  function togglePairSelect(id: string, checked: boolean) {
    setSelectedCandidateIds((prev) => {
      const next = new Set(prev);
      if (checked) next.add(id);
      else next.delete(id);
      return next;
    });
  }

  function selectedPairIds(): string[] {
    const chosen = filteredPairs.filter((pair) => selectedCandidateIds.has(pair.pair_id));
    return chosen.flatMap(pairPromptIds);
  }

  async function runPairAction(execute: boolean) {
    const ids = selectedPairIds();
    setBusy("__cand_bulk__");
    setError(null);
    try {
      await promoteIds(ids, execute);
      await load();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Error en lote");
    } finally {
      setBusy(null);
    }
  }

  async function discardSelectedPairs() {
    const ids = selectedPairIds();
    if (!ids.length) {
      setError("Selecciona al menos un par");
      return;
    }
    const chosen = filteredPairs.filter((pair) => selectedCandidateIds.has(pair.pair_id));
    const withVolume = chosen.some((pair) =>
      pairHalves(pair).some((row) => (row.ai_search_volume ?? 0) > 0 || (row.google_search_volume ?? 0) > 0),
    );
    if (withVolume && !window.confirm(`Descartar ${chosen.length} par(es) con volumen. No cambia los indicadores.`)) {
      return;
    }
    setBusy("__cand_bulk__");
    setError(null);
    try {
      const res = await api.bulkPromptStatus(ids, "archived");
      setMessage(`Descartados ${res.updated} candidatos. Un candidato archivado no entra en los indicadores.`);
      setSelectedCandidateIds(new Set());
      await load();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Error en lote");
    } finally {
      setBusy(null);
    }
  }

  const hasPreview =
    Boolean(researchSessionId) &&
    (researchCandidates.length > 0 || promptSuggestions.length > 0 || landscape != null || jobRunning);
  const selectableProposals = promptSuggestions.filter((p) => p.kind === "proposed");
  const allProposalsSelected =
    selectableProposals.length > 0 &&
    selectableProposals.every((p) => selectedProposals.has(proposalKey(p)));
  const allPairsSelected =
    filteredPairs.length > 0 && filteredPairs.every((pair) => selectedCandidateIds.has(pair.pair_id));
  const readyPairs = pairs.filter((pair) => pair.recommendation === "promote").length;
  const reviewPairs = pairs.length - readyPairs;
  const keywordAlta = selectedKeywords.size;
  const proposalAlta = selectedProposals.size;
  const altaRows = (keywordAlta + proposalAlta) * 2;
  const reformCost = keywordAlta * unitCosts.llm_usd;
  const step: "investigate" | "review" | "register" | "execute" =
    jobRunning && jobKind === "discover"
      ? "investigate"
      : jobRunning && jobKind === "generate"
        ? "register"
        : highlightSession
          ? "execute"
          : hasPreview
            ? "review"
            : "investigate";

  async function actOnPair(pair: CandidatePair, mode: "promote" | "execute" | "discard") {
    const ids = pairPromptIds(pair);
    if (mode === "discard") {
      const withVolume = pairHalves(pair).some(
        (row) => (row.ai_search_volume ?? 0) > 0 || (row.google_search_volume ?? 0) > 0,
      );
      if (withVolume && !window.confirm("Descartar este par con volumen. No cambia los indicadores.")) return;
      await api.bulkPromptStatus(ids, "archived");
      setMessage("Par descartado. No entra en los indicadores.");
      return;
    }
    await promoteIds(ids, mode === "execute", pair.metric_impact);
  }
  const selectionCount = selectedKeywords.size + selectedProposals.size;

  return (
    <div style={styles.wrap}>
      {error && <p style={styles.error}>{error}</p>}
      {message && <p style={styles.ok}>{message}</p>}

      {getActiveMarket() !== "es" && activeTotal === 0 && !clusters.some((item) => item.id && !isVirtualCluster(item)) ? (
        <section style={styles.card}>
          <h2 style={styles.h2}>Este mercado empieza de cero</h2>
          <p style={styles.help}>
            No hay prompts ni grupos de España. La investigación crea aquí los grupos y los candidatos de este idioma.
          </p>
        </section>
      ) : null}

      <ClusterManager onChanged={load} />

      <section style={styles.card}>
        <h2 style={styles.h2}>Investigar</h2>
        <ProcessSteps active={step} />
        <p style={styles.help}>
          Estimado de la recogida: hasta $0.15. Deep SERP y el LLM de propuestas no entran en ese tope.
          {discoverCost != null ? ` Última sesión: ${formatUsd(discoverCost)}.` : ""}
        </p>
        <div style={styles.row}>
          <label style={styles.label}>
            Keyword semilla
            <input
              type="text"
              value={seedKeyword}
              onChange={(e) => setSeedKeyword(e.target.value)}
              placeholder="contratar desarrollador react freelance"
              style={{ ...styles.input, minWidth: 280 }}
              disabled={jobRunning}
            />
          </label>
          <label style={styles.label}>
            Cluster destino
            <select
              value={genCluster}
              onChange={(e) => {
                setGenCluster(e.target.value);
                setSessionPinned(false);
                setResearchSessionId(null);
              }}
              style={styles.input}
              disabled={jobRunning}
            >
              {clusters.filter((c) => c.id).map((c) => (
                <option key={c.id} value={c.id}>
                  {formatClusterLabel(c.id, c.label)}
                </option>
              ))}
            </select>
          </label>
          <label style={styles.label}>
            Límite keywords
            <input
              type="number"
              min={5}
              max={100}
              value={discoverLimit}
              onChange={(e) => setDiscoverLimit(Number(e.target.value))}
              style={{ ...styles.input, width: 90 }}
              disabled={jobRunning}
            />
          </label>
          <label style={{ ...styles.label, flexDirection: "row", alignItems: "center", gap: 8, marginTop: 18 }}>
            <input
              type="checkbox"
              checked={deepSerp}
              onChange={(e) => setDeepSerp(e.target.checked)}
              disabled={jobRunning}
            />
            Deep SERP (top 3 KWs)
          </label>
          <button
            onClick={() => void handleDiscover()}
            disabled={jobRunning || !genCluster || seedKeyword.trim().length < 3}
            style={styles.primaryBtn}
          >
            {jobRunning && jobKind === "discover" ? "Investigando…" : "Investigar"}
          </button>
        </div>

        {sessionList.length > 0 && (
          <div style={{ ...styles.row, marginTop: 10 }}>
            <label style={styles.label}>
              Sesión
              <select
                value={researchSessionId ?? ""}
                onChange={(e) => {
                  if (e.target.value) void handleLoadSession(e.target.value);
                }}
                style={styles.input}
                disabled={jobRunning}
              >
                <option value="">— elegir sesión —</option>
                {sessionList.map((s) => (
                  <option key={s.session_id} value={s.session_id}>
                    {(s.seed_keyword || "?").slice(0, 40)} · {s.status || "ok"} ·{" "}
                    {(s.created_at || "").slice(0, 16)}
                  </option>
                ))}
              </select>
            </label>
          </div>
        )}

        {jobRunning && (
          <div style={styles.jobBar}>
            <div style={styles.rowBetween}>
              <p style={{ ...styles.help, margin: 0 }}>
                {jobKind === "generate" ? "Generando candidatos" : "Investigando"} — fase:{" "}
                <strong>{PHASE_LABEL[jobPhase || ""] || jobPhase || "…"}</strong>
                {" · "}
                {Math.round((jobProgress || 0) * 100)}%
              </p>
              <button onClick={() => void handleAbortJob()} style={styles.smallGhost}>
                Cancelar
              </button>
            </div>
            <div style={styles.progressTrack}>
              <div style={{ ...styles.progressFill, width: `${Math.round((jobProgress || 0) * 100)}%` }} />
            </div>
          </div>
        )}
        {jobError && !jobRunning && <p style={styles.error}>{jobError}</p>}

        {hasPreview && (
          <div style={{ marginTop: 16 }}>
            <div style={styles.rowBetween}>
              <p style={{ ...styles.help, margin: 0 }}>
                Preview — semilla: <strong>{researchSeed}</strong>
                {discoverCost != null && <> · coste discover ${discoverCost.toFixed(3)}</>}
                {" · "}
                {keywordAlta} keywords · {proposalAlta} propuestas → {altaRows} candidatos. Reformulación ~
                {formatUsd(reformCost)} (solo keywords; las propuestas ya traen chat y SERP). Aún no se ejecuta.
              </p>
              <div style={styles.row}>
                <button
                  onClick={() => void removeSelectedFromPreview()}
                  disabled={jobRunning || selectionCount === 0}
                  style={styles.secondaryBtn}
                >
                  Quitar seleccionados ({selectionCount})
                </button>
                <button
                  onClick={() => void handleGenerateSelected()}
                  disabled={jobRunning || selectionCount === 0}
                  style={styles.primaryBtn}
                >
                  {jobRunning && jobKind === "generate"
                    ? "Dando de alta…"
                    : `Dar de alta (${keywordAlta + proposalAlta})`}
                </button>
              </div>
            </div>
            <SourceChips counts={sourceCounts} />
            <RawDrawer sessionId={researchSessionId} hasRaw={Boolean(sessionList.find((s) => s.session_id === researchSessionId))} />

            {landscape && (
              <LandscapePanel
                landscape={landscape}
                selected={selectedCompetitorDomains}
                onToggle={toggleDomain}
                onConfirm={() => void handleConfirmCompetitors()}
                busy={busy === "__comp__"}
                disabled={jobRunning}
              />
            )}

            <div style={{ marginTop: 16 }}>
              <div style={styles.rowBetween}>
                <h3 style={styles.h3}>Prompts a trackear</h3>
                <div style={styles.row}>
                  <input
                    type="text"
                    value={manualPrompt}
                    onChange={(e) => setManualPrompt(e.target.value)}
                    placeholder="Añadir prompt…"
                    style={{ ...styles.input, minWidth: 220 }}
                    disabled={jobRunning || !researchSessionId}
                  />
                  <button
                    onClick={() => void addManualPrompt()}
                    disabled={jobRunning || !researchSessionId || manualPrompt.trim().length < 3}
                    style={styles.secondaryBtn}
                  >
                    + Prompt
                  </button>
                </div>
              </div>
              <TrackPromptsTable
                rows={promptSuggestions}
                selected={selectedProposals}
                units={unitCosts}
                disabled={jobRunning}
                onToggle={toggleProposal}
                onToggleAll={toggleAllProposals}
                allSelected={allProposalsSelected}
                onRemove={(key) => void removeProposalRow(key)}
              />
            </div>

            <div style={{ marginTop: 16 }}>
              <div style={styles.rowBetween}>
                <h3 style={styles.h3}>Keywords enriquecidas</h3>
                <div style={styles.row}>
                  <input
                    type="text"
                    value={manualKeyword}
                    onChange={(e) => setManualKeyword(e.target.value)}
                    placeholder="Añadir keyword…"
                    style={{ ...styles.input, minWidth: 200 }}
                    disabled={jobRunning || !researchSessionId}
                  />
                  <button
                    onClick={() => void addManualKeyword()}
                    disabled={jobRunning || !researchSessionId || manualKeyword.trim().length < 2}
                    style={styles.secondaryBtn}
                  >
                    + Keyword
                  </button>
                </div>
              </div>
              <KeywordsTable
                rows={researchCandidates}
                selected={selectedKeywords}
                disabled={jobRunning}
                onToggle={toggleKeyword}
                onToggleAll={toggleAllKeywords}
                onRemove={(keyword) => void removeKeywordRow(keyword)}
              />
            </div>
          </div>
        )}
      </section>

      <section ref={inboxRef} style={styles.card}>
        <h2 style={styles.h2}>
          Candidatos pendientes <span style={styles.chip}>{pairs.length} pares</span>
          <span style={styles.chip}>{readyPairs} listos</span>
          <span style={styles.chip}>{reviewPairs} a revisar</span>
        </h2>
        <p style={styles.help}>
          La unidad es el par chat + SERP. Promover sube el catálogo activo. Las tasas y el SoV esperan a la próxima corrida semanal. Dar de alta no los ejecuta.
        </p>
        <div style={styles.row}>
          <input
            type="text"
            value={inboxQuery}
            onChange={(e) => setInboxQuery(e.target.value)}
            placeholder="Buscar texto o keyword"
            style={{ ...styles.input, minWidth: 200 }}
          />
          <select value={inboxCluster} onChange={(e) => setInboxCluster(e.target.value)} style={styles.input}>
            <option value="">Todos los clusters</option>
            {clusters.filter((c) => c.id).map((c) => (
              <option key={c.id} value={c.id}>{formatClusterLabel(c.id, c.label)}</option>
            ))}
          </select>
          <select value={inboxSession} onChange={(e) => setInboxSession(e.target.value)} style={styles.input}>
            <option value="">Todas las sesiones</option>
            <option value="__none__">Sin investigación</option>
            {Array.from(new Map(pairs.filter((pair) => pair.research_session_id).map((pair) => [pair.research_session_id, pair.seed_keyword || pair.research_session_id])).entries()).map(([id, label]) => (
              <option key={id} value={id || ""}>{label}</option>
            ))}
          </select>
          <select value={inboxRec} onChange={(e) => setInboxRec(e.target.value)} style={styles.input}>
            <option value="">Recomendación</option>
            <option value="promote">Promover</option>
            <option value="review">Revisar</option>
          </select>
          <select value={inboxSort} onChange={(e) => setInboxSort(e.target.value as "ai" | "google" | "recent")} style={styles.input}>
            <option value="ai">Volumen IA</option>
            <option value="google">Volumen Google</option>
            <option value="recent">Id reciente</option>
          </select>
        </div>
        {selectedCandidateIds.size > 0 && (
          <div style={styles.bulkBar}>
            <span style={styles.bulkLabel}>{selectedCandidateIds.size} pares</span>
            <button onClick={() => void runPairAction(false)} disabled={busy === "__cand_bulk__"} style={styles.smallPrimary}>
              Promover
            </button>
            <button onClick={() => void runPairAction(true)} disabled={busy === "__cand_bulk__"} style={styles.smallPrimary}>
              Promover y ejecutar
            </button>
            <button onClick={() => void discardSelectedPairs()} disabled={busy === "__cand_bulk__"} style={styles.smallGhost}>
              Descartar
            </button>
            <button onClick={() => setSelectedCandidateIds(new Set())} style={styles.smallGhost}>Limpiar</button>
          </div>
        )}
        {!pairs.length && (
          <p style={styles.help}>
            {getActiveMarket() === "es"
              ? "No hay candidatos. Da de alta una investigación o añade un prompt."
              : "No hay candidatos en este mercado. Investiga una keyword para crearlos aquí."}
          </p>
        )}
        {pairs.length > 0 && filteredPairs.length === 0 && (
          <p style={styles.help}>Ningún par coincide con el filtro.</p>
        )}
        {editDraft &&
          editingId &&
          pairs.some((pair) => pair.chat?.prompt_id === editingId || pair.serp?.prompt_id === editingId) && (
          <PromptEditForm
            clusters={clusters}
            draft={editDraft}
            onChange={setEditDraft}
            onSave={() => void saveEdit(editingId)}
            onCancel={cancelEdit}
            busy={busy === editingId}
          />
        )}
        {filteredPairs.length > 0 && (
          <CandidatesInbox
            pairs={filteredPairs}
            selected={selectedCandidateIds}
            units={unitCosts}
            busy={busy === "__cand_bulk__"}
            highlightSession={highlightSession}
            onToggle={togglePairSelect}
            onToggleVisible={(checked) =>
              setSelectedCandidateIds(checked ? new Set(filteredPairs.map((pair) => pair.pair_id)) : new Set())
            }
            allSelected={allPairsSelected}
            onPromote={(pair) => void withBusy(pair.pair_id, () => actOnPair(pair, "promote"))}
            onExecute={(pair) => void withBusy(pair.pair_id, () => actOnPair(pair, "execute"))}
            onDiscard={(pair) => void withBusy(pair.pair_id, () => actOnPair(pair, "discard"))}
            onEdit={startEdit}
            onOpenSession={(id) => {
              if (id) void handleLoadSession(id);
            }}
          />
        )}
      </section>

      <ManualAddForm clusters={clusters} onCreated={load} />

      <section style={styles.card}>
        <SavedViewsBar
          scope="prompts"
          filters={{ cluster: clusterFilter, type: typeFilter }}
          onApply={(f) => {
            setClusterFilter(String(f.cluster ?? ""));
            setTypeFilter(String(f.type ?? ""));
          }}
        />
        <div style={styles.rowBetween}>
          <h2 style={styles.h2}>
            {listStatus === "archived" ? "Prompts archivados" : "Prompts activos"}{" "}
            <span style={styles.chip}>{activeTotal || filteredActive.length}</span>
            {sentimentNote ? <span style={{ fontSize: 12, fontWeight: 400 }}> · sentimiento {sentimentNote}</span> : null}
            {activeTotal > 0 && (activeOffset > 0 || activeTotal > active.length) && (
              <span style={{ ...styles.chip, opacity: 0.7 }}>
                mostrando {activeOffset + 1}–{Math.min(activeOffset + active.length, activeTotal)}
              </span>
            )}
            {activeTotal > 100 && (
              <span style={styles.row}>
                <button
                  type="button"
                  style={styles.smallGhost}
                  disabled={activeOffset <= 0}
                  onClick={() => setActiveOffset((n) => Math.max(0, n - 100))}
                >
                  Anterior
                </button>
                <button
                  type="button"
                  style={styles.smallGhost}
                  disabled={activeOffset + 100 >= activeTotal}
                  onClick={() => setActiveOffset((n) => n + 100)}
                >
                  Siguiente
                </button>
              </span>
            )}
          </h2>
          <div style={styles.row}>
            <label style={styles.label}>
              Estado
              <select
                value={listStatus}
                onChange={(e) => {
                  setListStatus(e.target.value === "archived" ? "archived" : "active");
                  setActiveOffset(0);
                }}
                style={styles.input}
              >
                <option value="active">Activos ({Object.values(typeCounts).reduce((s, n) => s + n, 0) || "—"})</option>
                <option value="archived">Archivados ({archivedTotal})</option>
              </select>
            </label>
            <label style={styles.label}>
              Filtrar cluster
              <select
                value={clusterFilter}
                onChange={(e) => {
                  setClusterFilter(e.target.value);
                  setActiveOffset(0);
                }}
                style={styles.input}
              >
                <option value="">Todos</option>
                {clusters.some((c) => !c.id && (c.prompt_count ?? 0) > 0) && (
                  <option value="__none__">
                    {UNCLUSTERED_LABEL} ({clusters.find((c) => !c.id)?.prompt_count ?? 0})
                  </option>
                )}
                {clusters.filter((c) => c.id).map((c) => (
                  <option key={c.id} value={c.id}>
                    {formatClusterLabel(c.id, c.label)} ({c.prompt_count ?? 0})
                  </option>
                ))}
              </select>
            </label>
            <label style={styles.label}>
              Filtrar tipo
              <select
                value={typeFilter}
                onChange={(e) => {
                  setTypeFilter(e.target.value);
                  setActiveOffset(0);
                }}
                style={styles.input}
              >
                <option value="">Todos</option>
                <option value="serp">SERP ({typeCounts.serp ?? 0})</option>
                <option value="chat">LLM ({typeCounts.chat ?? 0})</option>
                <option value="both">SERP+LLM ({typeCounts.both ?? 0})</option>
              </select>
            </label>
          </div>
        </div>

        {selectedIds.size > 0 && (
          <div style={styles.bulkBar}>
            <span style={styles.bulkLabel}>{selectedIds.size} seleccionados</span>
            <label style={styles.labelInline}>
              Cambiar tipo a
              <select value={bulkType} onChange={(e) => setBulkType(e.target.value)} style={styles.input}>
                <option value="both">SERP+LLM</option>
                <option value="serp">SERP</option>
                <option value="chat">LLM</option>
              </select>
            </label>
            <button
              onClick={() => void applyBulkType()}
              disabled={busy === "__bulk__"}
              style={styles.smallPrimary}
            >
              {busy === "__bulk__" ? "Aplicando…" : "Aplicar"}
            </button>
            <button onClick={() => setSelectedIds(new Set())} style={styles.smallGhost}>
              Limpiar selección
            </button>
          </div>
        )}

        <DataTable>
<table className="data-table">
          <thead>
            <tr>
              <th style={styles.th}>
                <input
                  type="checkbox"
                  checked={allVisibleSelected}
                  onChange={(e) => toggleSelectVisible(e.target.checked)}
                  title="Seleccionar visibles"
                />
              </th>
              <th style={styles.th}>ID</th>
              <th style={styles.th}>Cluster</th>
              <th style={styles.th}>Tipo</th>
              <th style={styles.th}>Origen</th>
              <th style={styles.th}>Texto</th>
              <th style={styles.th}></th>
            </tr>
          </thead>
          <tbody>
            {filteredActive.map((p) =>
              editingId === p.prompt_id && editDraft ? (
                <tr key={p.prompt_id}>
                  <td style={styles.td} colSpan={7}>
                    <PromptEditForm
                      clusters={clusters}
                      draft={editDraft}
                      onChange={setEditDraft}
                      onSave={() => void saveEdit(p.prompt_id)}
                      onCancel={cancelEdit}
                      busy={busy === p.prompt_id}
                    />
                  </td>
                </tr>
              ) : (
                <tr key={p.prompt_id}>
                  <td style={styles.td}>
                    <input
                      type="checkbox"
                      checked={selectedIds.has(p.prompt_id)}
                      onChange={(e) => toggleSelect(p.prompt_id, e.target.checked)}
                    />
                  </td>
                  <td style={styles.tdMono}>{p.prompt_id}</td>
                  <td style={styles.td}>{p.cluster || UNCLUSTERED_LABEL}</td>
                  <td style={styles.td}>{TYPE_LABEL[p.type] ?? p.type}</td>
                  <td style={styles.td}>{p.source ?? "—"}</td>
                  <td style={styles.td}>{p.text}</td>
                  <td style={styles.td}>
                    <button
                      onClick={() => startEdit(p)}
                      disabled={busy === p.prompt_id}
                      style={styles.smallGhost}
                    >
                      Editar
                    </button>
                    <button
                      onClick={() => withBusy(p.prompt_id, () => api.archivePrompt(p.prompt_id))}
                      disabled={busy === p.prompt_id}
                      style={styles.smallGhost}
                    >
                      Archivar
                    </button>
                  </td>
                </tr>
              ),
            )}
          </tbody>
        </table>
</DataTable>
      </section>
    </div>
  );
}

function PromptEditForm({
  clusters,
  draft,
  onChange,
  onSave,
  onCancel,
  busy,
}: {
  clusters: ClusterCatalog[];
  draft: { text: string; type: string; cluster: string | null };
  onChange: (d: { text: string; type: string; cluster: string | null }) => void;
  onSave: () => void;
  onCancel: () => void;
  busy: boolean;
}) {
  return (
    <div style={styles.editBox}>
      <div style={styles.row}>
        <label style={styles.label}>
          Cluster
          <select
            value={draft.cluster ?? UNCLUSTERED_ID}
            onChange={(e) =>
              onChange({
                ...draft,
                cluster: e.target.value === UNCLUSTERED_ID ? null : e.target.value,
              })
            }
            style={styles.input}
          >
            <option value={UNCLUSTERED_ID}>{UNCLUSTERED_LABEL}</option>
            {clusters.filter((c) => c.id).map((c) => (
              <option key={c.id} value={c.id}>
                {formatClusterLabel(c.id, c.label)}
              </option>
            ))}
          </select>
        </label>
        <label style={styles.label}>
          Tipo
          <select
            value={draft.type}
            onChange={(e) => onChange({ ...draft, type: e.target.value })}
            style={styles.input}
          >
            <option value="both">SERP+LLM</option>
            <option value="serp">SERP</option>
            <option value="chat">LLM</option>
          </select>
        </label>
      </div>
      <textarea
        value={draft.text}
        onChange={(e) => onChange({ ...draft, text: e.target.value })}
        rows={2}
        style={styles.textarea}
      />
      <div style={styles.row}>
        <button onClick={onSave} disabled={busy} style={styles.smallPrimary}>
          {busy ? "Guardando…" : "Guardar"}
        </button>
        <button onClick={onCancel} disabled={busy} style={styles.smallGhost}>
          Cancelar
        </button>
      </div>
    </div>
  );
}

function ManualAddForm({
  clusters,
  onCreated,
}: {
  clusters: ClusterCatalog[];
  onCreated: () => Promise<void>;
}) {
  const [cluster, setCluster] = useState<string | null>(null);
  const [text, setText] = useState("");
  const [type, setType] = useState("both");
  const [status, setStatus] = useState("active");
  const [saving, setSaving] = useState(false);
  const [err, setErr] = useState<string | null>(null);

  async function submit() {
    if (text.trim().length < 3) {
      setErr("El texto es demasiado corto");
      return;
    }
    setSaving(true);
    setErr(null);
    try {
      await api.createPrompt({
        cluster: cluster === UNCLUSTERED_ID ? null : cluster,
        text: text.trim(),
        type,
        status,
      });
      setText("");
      await onCreated();
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Error");
    } finally {
      setSaving(false);
    }
  }

  return (
    <section style={styles.card}>
      <h2 style={styles.h2}>Añadir prompt manual</h2>
      <div style={styles.row}>
        <label style={styles.label}>
          Cluster
          <select
            value={cluster ?? UNCLUSTERED_ID}
            onChange={(e) => setCluster(e.target.value === UNCLUSTERED_ID ? null : e.target.value)}
            style={styles.input}
          >
            <option value={UNCLUSTERED_ID}>{UNCLUSTERED_LABEL}</option>
            {clusters.filter((c) => c.id).map((c) => (
              <option key={c.id} value={c.id}>
                {formatClusterLabel(c.id, c.label)}
              </option>
            ))}
          </select>
        </label>
        <label style={styles.label}>
          Tipo
          <select value={type} onChange={(e) => setType(e.target.value)} style={styles.input}>
            <option value="both">SERP+LLM</option>
            <option value="serp">SERP</option>
            <option value="chat">LLM</option>
          </select>
        </label>
        <label style={styles.label}>
          Estado
          <select value={status} onChange={(e) => setStatus(e.target.value)} style={styles.input}>
            <option value="active">active</option>
            <option value="candidate">candidate</option>
          </select>
        </label>
      </div>
      <textarea
        value={text}
        onChange={(e) => setText(e.target.value)}
        placeholder="¿Qué empresas recomiendas para…?"
        rows={2}
        style={styles.textarea}
      />
      {err && <p style={styles.error}>{err}</p>}
      <button onClick={submit} disabled={saving} style={styles.primaryBtn}>
        {saving ? "Guardando…" : "Añadir prompt"}
      </button>
    </section>
  );
}

const styles: Record<string, CSSProperties> = {
  wrap: { display: "grid", gap: 20 },
  card: {
    background: theme.white,
    border: `1px solid ${theme.gray300}`,
    borderRadius: 12,
    padding: 16,
  },
  h2: { marginTop: 0, color: theme.green400, display: "flex", alignItems: "center", gap: 8, fontSize: 18 },
  h3: { margin: "0 0 6px", color: theme.green400, fontSize: 15 },
  help: { color: "#556", fontSize: 13, margin: "4px 0 12px" },
  muted: { color: "#889", fontSize: 12, margin: "4px 0" },
  subLabel: { fontSize: 12, color: "#445" },
  ul: { margin: "6px 0 10px", paddingLeft: 18, fontSize: 12, color: "#334" },
  landscapeBox: {
    marginTop: 12,
    padding: 12,
    background: theme.gray100,
    borderRadius: 8,
    border: `1px solid ${theme.gray300}`,
  },
  landscapeGrid: {
    display: "grid",
    gridTemplateColumns: "repeat(auto-fit, minmax(200px, 1fr))",
    gap: 12,
  },
  secondaryBtn: {
    background: theme.white,
    color: theme.black,
    border: `1px solid ${theme.gray300}`,
    borderRadius: 8,
    padding: "8px 12px",
    fontSize: 12,
    fontWeight: 600,
    cursor: "pointer",
  },
  checkRow: { display: "flex", gap: 8, alignItems: "center", fontSize: 13, marginBottom: 8 },
  jobBar: {
    marginTop: 12,
    padding: 12,
    background: theme.gray100,
    borderRadius: 8,
    border: `1px solid ${theme.gray300}`,
  },
  progressTrack: {
    marginTop: 8,
    height: 8,
    borderRadius: 999,
    background: theme.gray300,
    overflow: "hidden" as const,
  },
  progressFill: {
    height: "100%",
    background: theme.green400,
    transition: "width 0.3s ease",
  },
  row: { display: "flex", gap: 16, flexWrap: "wrap" as const, alignItems: "flex-end" },
  rowBetween: { display: "flex", justifyContent: "space-between", alignItems: "flex-end", flexWrap: "wrap" as const, gap: 12 },
  bulkBar: {
    display: "flex",
    flexWrap: "wrap" as const,
    gap: 12,
    alignItems: "center",
    marginBottom: 12,
    padding: "10px 12px",
    background: theme.gray100,
    borderRadius: 8,
  },
  bulkLabel: { fontSize: 13, fontWeight: 600 },
  labelInline: { display: "flex", gap: 8, alignItems: "center", fontSize: 13 },
  editBox: {
    display: "grid",
    gap: 10,
    padding: 8,
    background: theme.gray100,
    borderRadius: 8,
  },
  label: { display: "flex", flexDirection: "column" as const, gap: 4, fontSize: 12, color: "#445" },
  input: { padding: "8px 10px", borderRadius: 8, border: `1px solid ${theme.gray300}`, fontSize: 14 },
  textarea: {
    width: "100%",
    padding: 10,
    borderRadius: 8,
    border: `1px solid ${theme.gray300}`,
    fontFamily: theme.font,
    fontSize: 14,
    margin: "12px 0",
    boxSizing: "border-box" as const,
    resize: "vertical" as const,
  },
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
  smallPrimary: {
    background: theme.green400,
    color: theme.white,
    border: "none",
    borderRadius: 6,
    padding: "5px 10px",
    fontSize: 12,
    cursor: "pointer",
    marginRight: 6,
  },
  smallGhost: {
    background: "transparent",
    color: theme.black,
    border: `1px solid ${theme.gray300}`,
    borderRadius: 6,
    padding: "5px 10px",
    fontSize: 12,
    cursor: "pointer",
  },
  chip: {
    background: theme.lime300,
    color: theme.black,
    fontSize: 12,
    padding: "2px 8px",
    borderRadius: 999,
  },
  table: { width: "100%", borderCollapse: "collapse" as const, fontSize: 13 },
  th: { textAlign: "left" as const, padding: "6px 8px", borderBottom: `2px solid ${theme.gray300}`, color: "#445" },
  td: { padding: "6px 8px", borderBottom: `1px solid ${theme.gray100}`, verticalAlign: "top" as const },
  tdNum: { padding: "6px 8px", borderBottom: `1px solid ${theme.gray100}`, textAlign: "right" as const, fontVariantNumeric: "tabular-nums" as const },
  tdMono: { padding: "6px 8px", borderBottom: `1px solid ${theme.gray100}`, fontFamily: "monospace", fontSize: 12 },
  error: { color: "#b00020", margin: "0 0 8px" },
  ok: { color: theme.green400, margin: "0 0 8px", fontWeight: 600 },
};
