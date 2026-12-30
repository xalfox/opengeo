import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
  type ReactNode,
} from "react";
import { api, type KpiCompare, type Kpis, type RunRecord } from "./api/api";
import { theme } from "./theme";

export type ScopeMode = "latest_run" | "latest_available" | "week" | "run_id" | "compare";

export type ScopeParams = {
  week?: string;
  run_id?: string;
  latest_run?: boolean;
  allow_partial?: boolean;
};

type DataScopeContextValue = {
  scopeMode: ScopeMode;
  setScopeMode: (mode: ScopeMode) => void;
  selectedRunId: string;
  setSelectedRunId: (id: string) => void;
  compareRunA: string;
  setCompareRunA: (id: string) => void;
  compareRunB: string;
  setCompareRunB: (id: string) => void;
  includeHidden: boolean;
  setIncludeHidden: (v: boolean) => void;
  runs: RunRecord[];
  kpisWeek: Kpis | null;
  kpisScoped: Kpis | null;
  compareData: KpiCompare | null;
  scopeParams: ScopeParams;
  scopeLabel: string;
  allowPartial: boolean;
  loading: boolean;
  error: string | null;
  refresh: () => Promise<void>;
  toggleHideRun: (runId: string, hidden?: boolean) => Promise<void>;
};

const DataScopeContext = createContext<DataScopeContextValue | null>(null);

export function DataScopeProvider({ children }: { children: ReactNode }) {
  const [scopeMode, setScopeMode] = useState<ScopeMode>("latest_run");
  const [selectedRunId, setSelectedRunId] = useState("");
  const [compareRunA, setCompareRunA] = useState("");
  const [compareRunB, setCompareRunB] = useState("");
  const [includeHidden, setIncludeHidden] = useState(false);
  const [runs, setRuns] = useState<RunRecord[]>([]);
  const [kpisWeek, setKpisWeek] = useState<Kpis | null>(null);
  const [kpisScoped, setKpisScoped] = useState<Kpis | null>(null);
  const [compareData, setCompareData] = useState<KpiCompare | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const allowPartial = scopeMode === "latest_available";

  const scopeParams = useMemo((): ScopeParams => {
    if (scopeMode === "latest_run") return { latest_run: true, allow_partial: false };
    if (scopeMode === "latest_available") return { latest_run: true, allow_partial: true };
    if (scopeMode === "run_id" && selectedRunId) return { run_id: selectedRunId };
    if (scopeMode === "compare" && compareRunB) return { run_id: compareRunB };
    return { week: kpisWeek?.week ?? undefined };
  }, [scopeMode, selectedRunId, compareRunB, kpisWeek?.week]);

  const scopeLabel = useMemo(() => {
    if (scopeMode === "latest_run" || scopeMode === "latest_available") {
      const id = kpisScoped?.run_id ?? runs.find((r) => !r.hidden)?.run_id;
      const llmId = kpisScoped?.llm_run_id;
      const prefix =
        scopeMode === "latest_available" ? "Última disponible" : "Última completa";
      const partial = kpisScoped?.data_health?.using_partial ? " · parcial" : "";
      if (!id) return prefix;
      if (llmId && llmId !== id) return `${prefix} (${id} · LLM ${llmId}${partial})`;
      return `${prefix} (${id}${partial})`;
    }
    if (scopeMode === "week") return `Semana ${kpisWeek?.week ?? "—"}`;
    if (scopeMode === "run_id") return selectedRunId ? `Ejecución ${selectedRunId}` : "Elegir ejecución…";
    if (scopeMode === "compare") {
      return compareRunA && compareRunB ? `Comparar ${compareRunA} → ${compareRunB}` : "Comparar ejecuciones…";
    }
    return "—";
  }, [
    scopeMode,
    kpisScoped?.run_id,
    kpisScoped?.llm_run_id,
    kpisScoped?.data_health?.using_partial,
    kpisWeek?.week,
    selectedRunId,
    compareRunA,
    compareRunB,
    runs,
  ]);

  const refresh = useCallback(async () => {
    try {
      setLoading(true);
      setError(null);

      // Build the scoped-KPI call alongside runs to avoid a sequential second fetch.
      let scopedKpiCall: Promise<Kpis | null>;
      if (scopeMode === "compare") {
        scopedKpiCall = Promise.resolve(null); // handled after runs arrive
      } else if (scopeMode === "latest_run" || scopeMode === "latest_available") {
        scopedKpiCall = api.kpis({
          latest_run: true,
          allow_partial: scopeMode === "latest_available",
        });
      } else if (scopeMode === "run_id" && selectedRunId) {
        scopedKpiCall = api.kpis({ run_id: selectedRunId });
      } else {
        scopedKpiCall = Promise.resolve(null); // will use kw
      }

      const [kw, runRows, scopedOrNull] = await Promise.all([
        api.kpis(),
        api.runs({ limit: 80, include_hidden: includeHidden }),
        scopedKpiCall,
      ]);
      setKpisWeek(kw);
      setRuns(runRows);

      if (scopeMode === "compare") {
        if (compareRunA && compareRunB) {
          const cmp = await api.kpisCompare(compareRunA, compareRunB);
          setCompareData(cmp);
          setKpisScoped(cmp.b);
        } else {
          setCompareData(null);
          // keep previous kpisScoped (SWR)
        }
      } else if (scopedOrNull) {
        setKpisScoped(scopedOrNull);
        setCompareData(null);
      } else {
        // week mode or unresolved run_id: fall back to kpisWeek
        setKpisScoped(kw);
        setCompareData(null);
      }
    } catch (e) {
      setError(e instanceof Error ? e.message : "Error cargando scope");
    } finally {
      setLoading(false);
    }
  }, [includeHidden, scopeMode, selectedRunId, compareRunA, compareRunB]);

  useEffect(() => {
    void refresh();
  }, [refresh]);

  const toggleHideRun = useCallback(
    async (runId: string, hidden?: boolean) => {
      if (hidden) await api.unhideRun(runId);
      else await api.hideRun(runId);
      await refresh();
    },
    [refresh],
  );

  const value = useMemo(
    () => ({
      scopeMode,
      setScopeMode,
      selectedRunId,
      setSelectedRunId,
      compareRunA,
      setCompareRunA,
      compareRunB,
      setCompareRunB,
      includeHidden,
      setIncludeHidden,
      runs,
      kpisWeek,
      kpisScoped,
      compareData,
      scopeParams,
      scopeLabel,
      allowPartial,
      loading,
      error,
      refresh,
      toggleHideRun,
    }),
    [
      scopeMode,
      selectedRunId,
      compareRunA,
      compareRunB,
      includeHidden,
      runs,
      kpisWeek,
      kpisScoped,
      compareData,
      scopeParams,
      scopeLabel,
      allowPartial,
      loading,
      error,
      refresh,
      toggleHideRun,
    ],
  );

  return <DataScopeContext.Provider value={value}>{children}</DataScopeContext.Provider>;
}

export function useDataScope() {
  const ctx = useContext(DataScopeContext);
  if (!ctx) throw new Error("useDataScope must be used within DataScopeProvider");
  return ctx;
}

export function ScopeSelector({ showCompare = true }: { showCompare?: boolean }) {
  const {
    scopeMode,
    setScopeMode,
    selectedRunId,
    setSelectedRunId,
    compareRunA,
    setCompareRunA,
    compareRunB,
    setCompareRunB,
    includeHidden,
    setIncludeHidden,
    runs,
    scopeLabel,
    compareData,
    toggleHideRun,
  } = useDataScope();

  const compareWarn =
    scopeMode === "compare" &&
    compareData &&
    (compareData.compatible === false || compareData.confidence === "incomparable");

  return (
    <div style={styles.scopeCol}>
      <div style={styles.scopeRow}>
        <span style={styles.chip}>{scopeLabel}</span>
        <label style={styles.scopeLabel}>
          Vista
          <select
            value={scopeMode}
            onChange={(e) => setScopeMode(e.target.value as ScopeMode)}
            className="control"
            style={styles.scopeSelect}
          >
            <option value="latest_run">Última completa (ok)</option>
            <option value="latest_available">Última disponible (puede ser parcial)</option>
            <option value="week">Semana</option>
            <option value="run_id">Ejecución concreta</option>
            {showCompare && <option value="compare">Comparar</option>}
          </select>
        </label>
        {scopeMode === "run_id" && (
          <label style={styles.scopeLabel}>
            Ejecución
            <select
              value={selectedRunId}
              onChange={(e) => setSelectedRunId(e.target.value)}
              className="control"
              style={styles.scopeSelect}
            >
              <option value="">—</option>
              {runs.map((r) => (
                <option key={r.run_id} value={r.run_id}>
                  {r.run_id} · {r.status ?? "—"} · {r.mode ?? "—"}
                  {r.hidden ? " (oculta)" : ""}
                </option>
              ))}
            </select>
          </label>
        )}
        {scopeMode === "compare" && (
          <>
            <label style={styles.scopeLabel}>
              Base (A)
              <select value={compareRunA} onChange={(e) => setCompareRunA(e.target.value)} className="control" style={styles.scopeSelect}>
                <option value="">—</option>
                {runs.map((r) => (
                  <option key={r.run_id} value={r.run_id}>
                    {r.run_id} · {r.status ?? "—"} · {r.mode ?? "—"}
                  </option>
                ))}
              </select>
            </label>
            <label style={styles.scopeLabel}>
              Nueva (B)
              <select value={compareRunB} onChange={(e) => setCompareRunB(e.target.value)} className="control" style={styles.scopeSelect}>
                <option value="">—</option>
                {runs.map((r) => (
                  <option key={r.run_id} value={r.run_id}>
                    {r.run_id} · {r.status ?? "—"} · {r.mode ?? "—"}
                  </option>
                ))}
              </select>
            </label>
          </>
        )}
        <label style={styles.scopeCheck}>
          <input type="checkbox" checked={includeHidden} onChange={(e) => setIncludeHidden(e.target.checked)} />
          Mostrar ocultas
        </label>
        {scopeMode === "run_id" && selectedRunId && (
          <button
            style={styles.scopeBtn}
            onClick={() => {
              const r = runs.find((x) => x.run_id === selectedRunId);
              void toggleHideRun(selectedRunId, r?.hidden);
            }}
          >
            {runs.find((x) => x.run_id === selectedRunId)?.hidden ? "Mostrar" : "Ocultar"}
          </button>
        )}
      </div>
      {compareWarn && (
        <p style={styles.warn}>
          Las corridas seleccionadas no son comparables (modos o prompts sin solape). Los deltas están ocultos.
        </p>
      )}
    </div>
  );
}

const styles: Record<string, React.CSSProperties> = {
  scopeCol: { display: "grid", gap: 8 },
  scopeRow: {
    display: "flex",
    gap: 10,
    alignItems: "flex-end",
    flexWrap: "wrap",
    background: theme.white,
    border: `1px solid ${theme.gray300}`,
    borderRadius: theme.radius.md,
    padding: "12px 16px",
  },
  chip: {
    fontSize: 12,
    fontWeight: 600,
    background: theme.lime300,
    color: theme.black,
    padding: "4px 10px",
    borderRadius: 999,
  },
  scopeLabel: { display: "grid", gap: 4, fontSize: theme.type.kicker, fontWeight: 600 },
  scopeSelect: {
    minWidth: 180,
  },
  scopeCheck: { display: "flex", gap: 8, alignItems: "center", fontSize: 12, marginLeft: "auto" },
  scopeBtn: {
    border: `1px solid ${theme.gray300}`,
    background: theme.gray100,
    borderRadius: theme.radius.sm,
    height: theme.controlHeight,
    padding: "0 12px",
    cursor: "pointer",
    fontSize: theme.type.body,
    fontFamily: theme.font,
  },
  warn: { margin: 0, fontSize: 12, color: "#b00020" },
};
