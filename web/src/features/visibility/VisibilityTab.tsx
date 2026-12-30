import { Suspense, lazy, useEffect, useMemo, useState } from "react";
import { useSearchParams } from "react-router-dom";
import {
  api,
  type ClusterSummary,
  type Competitor,
  type GapPrompts,
  type GapRow,
  type ClusterEngine,
} from "../../shared/api/api";
import { ScopeSelector, useDataScope } from "../../shared/DataScopeContext";
import { useAuth } from "../../shared/auth/AuthContext";
import { CompareTable } from "../../shared/ui/CompareTable";
import { DataHealthStrip } from "../../shared/ui/DataHealthStrip";
import { KpiBar } from "../../shared/ui/KpiBar";
import { WhatChangedBlock } from "../../shared/ui/WhatChangedBlock";
import { PromptMoversBlock } from "../../shared/ui/PromptMoversBlock";
import { AnnotationsStrip } from "../../shared/ui/AnnotationsStrip";
import { PromptDetailDrawer } from "../../shared/ui/VisibilityDetail";
import { buildKpiSparkSeries } from "../../shared/metrics/sparkSeries";
import { theme } from "../../shared/theme";
import { ClusterCards } from "./ClusterCards";
import { CompetitorsSummary } from "./CompetitorsSummary";
import { GapsTable } from "./GapsTable";

const SerpSovChart = lazy(() =>
  import("./SerpSovChart").then((m) => ({ default: m.SerpSovChart })),
);
const SovChart = lazy(() => import("./SovChart").then((m) => ({ default: m.SovChart })));

export function VisibilityTab() {
  const { can } = useAuth();
  const [searchParams] = useSearchParams();
  const periodParam = searchParams.get("period") || undefined;
  const {
    scopeParams,
    scopeLabel,
    scopeMode,
    kpisScoped,
    compareData,
    allowPartial,
    loading,
    error: scopeError,
  } = useDataScope();
  const [clusters, setClusters] = useState<ClusterSummary[]>([]);
  const [sov, setSov] = useState<ClusterEngine[]>([]);
  const [gaps, setGaps] = useState<GapRow[]>([]);
  const [gapsLoading, setGapsLoading] = useState(false);
  const [tracked, setTracked] = useState<Competitor[]>([]);
  const [discovered, setDiscovered] = useState<Competitor[]>([]);
  const [clusterFilter, setClusterFilter] = useState("");
  const [engineFilter, setEngineFilter] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [gapDetail, setGapDetail] = useState<GapPrompts | null>(null);
  const [gapLoading, setGapLoading] = useState(false);
  const [detailPromptId, setDetailPromptId] = useState<string | null>(null);

  useEffect(() => {
    (async () => {
      try {
        const [c, s, t, d] = await Promise.all([
          api.clusters(),
          api.sov({ weeks: 12, week: periodParam }),
          api.competitors("tracked"),
          api.newCompetitors(50),
        ]);
        setClusters(Array.isArray(c) ? c : []);
        setSov(Array.isArray(s) ? s : []);
        setTracked(Array.isArray(t) ? t : []);
        setDiscovered(Array.isArray(d?.items) ? d.items : []);
      } catch (e) {
        setError(e instanceof Error ? e.message : "Error cargando datos");
      }
    })();
  }, [periodParam]);

  useEffect(() => {
    if (scopeMode === "compare") {
      setGaps([]);
      setGapsLoading(false);
      setGapDetail(null);
      return;
    }
    (async () => {
      try {
        setGapsLoading(true);
        const g = await api.gaps(0.3, scopeParams);
        setGaps(Array.isArray(g) ? g : []);
      } catch (e) {
        setError(e instanceof Error ? e.message : "Error cargando gaps");
        setGaps([]);
      } finally {
        setGapsLoading(false);
      }
    })();
  }, [scopeParams, scopeMode]);

  const clusterIds = useMemo(() => clusters.map((c) => c.id), [clusters]);
  const engines = useMemo(() => Array.from(new Set(sov.map((s) => s.engine))), [sov]);
  const sparkSeries = useMemo(() => buildKpiSparkSeries(sov, 8), [sov]);
  const isCompare = scopeMode === "compare";

  return (
    <>
      {(error || scopeError) && <p style={styles.error}>{error || scopeError}</p>}
      <ScopeSelector />
      <DataHealthStrip health={kpisScoped?.data_health} loading={loading} />
      <AnnotationsStrip />
      <TopicsLine />
      <KpiBar
        kpis={kpisScoped}
        scopeLabel={scopeLabel}
        compareData={compareData}
        loading={loading}
        sparkSeries={sparkSeries}
      />
      {isCompare && <CompareTable compare={compareData} loading={loading} />}
      {!isCompare && (scopeMode === "latest_run" || scopeMode === "latest_available") && (
        <>
          <WhatChangedBlock allowPartial={allowPartial} enabled />
          <PromptMoversBlock allowPartial={allowPartial} enabled />
        </>
      )}
      {isCompare && (
        <p style={styles.note}>
          Las tarjetas de cluster y charts semanales no entran en el compare (vista semanal agregada).
          Los Gaps pertenecen a una corrida individual y no se incluyen en la comparación.
        </p>
      )}
      <ClusterCards clusters={clusters} />
      <Suspense fallback={<p style={styles.chartLoading}>Cargando gráficos…</p>}>
        <SerpSovChart clusters={clusters} />
        <SovChart
          data={sov}
          cluster={clusterFilter}
          engine={engineFilter}
          onClusterChange={setClusterFilter}
          onEngineChange={setEngineFilter}
          clusters={clusterIds}
          engines={engines}
          scopeLabel={scopeLabel}
        />
      </Suspense>
      {!isCompare && (
        <GapsTable
          gaps={gaps}
          threshold={0.3}
          scopeLabel={scopeLabel}
          loading={gapsLoading && gaps.length === 0}
          onSelect={async (g) => {
            try {
              setGapLoading(true);
              setGapDetail(null);
              const d = await api.gapPrompts({
                cluster: g.cluster,
                engine: g.engine,
                ...scopeParams,
                limit: 250,
              });
              setGapDetail(d);
            } catch (e) {
              setError(e instanceof Error ? e.message : "Error cargando prompts del gap");
            } finally {
              setGapLoading(false);
            }
          }}
          onTrackCompetitor={
            can("mutate_competitors")
              ? async (domain) => {
            try {
              await api.updateCompetitor(domain, { status: "tracked" });
              const [t, d] = await Promise.all([
                api.competitors("tracked"),
                api.newCompetitors(50),
              ]);
              setTracked(Array.isArray(t) ? t : []);
              setDiscovered(Array.isArray(d?.items) ? d.items : []);
            } catch (e) {
              setError(e instanceof Error ? e.message : "Error trackeando competidor");
            }
          }
              : undefined
          }
          onCreateOpportunity={async (g) => {
            try {
              const detail = await api.gapPrompts({
                cluster: g.cluster,
                engine: g.engine,
                ...scopeParams,
                limit: 5,
              });
              const sample = detail.prompts?.[0];
              if (!sample?.prompt_id) {
                setError("No hay prompt muestra para este gap");
                return;
              }
              const impact = Math.round((1 - Number(g.presence_rate || 0)) * 10000) / 10000;
              await api.createOpportunity({
                prompt_id: sample.prompt_id,
                engine: g.engine,
                cluster: g.cluster,
                rival_domain: g.top_competitor ?? undefined,
                impact_score: impact,
                opportunity_type: "gap_visibilidad",
                title: `Gap de visibilidad: ${g.cluster}/${g.engine}`,
                action: `Cerrar gap de visibilidad en ${g.cluster} · ${g.engine}${
                  g.top_competitor ? ` frente a ${g.top_competitor}` : ""
                }.`,
                source_run_id: detail.run_id ?? undefined,
                notes: `Manual desde Gaps · presence=${g.presence_rate}`,
              });
            } catch (e) {
              setError(e instanceof Error ? e.message : "Error creando oportunidad");
            }
          }}
        />
      )}
      <CompetitorsSummary tracked={tracked} discovered={discovered} />

      {(gapLoading || gapDetail) && (
        <div style={styles.overlay} onClick={() => setGapDetail(null)}>
          <aside style={styles.drawer} onClick={(e) => e.stopPropagation()}>
            <button style={styles.close} onClick={() => setGapDetail(null)}>
              ✕
            </button>
            <h3 style={styles.drawerTitle}>Prompts sin visibilidad</h3>
            {gapLoading && <p style={styles.drawerMeta}>Cargando…</p>}
            {gapDetail && (
              <>
                <p style={styles.drawerMeta}>
                  {gapDetail.cluster} · {gapDetail.engine} · run {gapDetail.run_id ?? "—"}
                </p>
                <p style={styles.drawerMeta}>
                  {gapDetail.missing}/{gapDetail.total} prompts sin señal
                </p>
                <div style={styles.drawerList}>
                  {gapDetail.prompts.map((p) => (
                    <button
                      key={p.prompt_id}
                      type="button"
                      style={styles.drawerItemBtn}
                      onClick={() => {
                        setGapDetail(null);
                        setDetailPromptId(p.prompt_id);
                      }}
                    >
                      <div style={styles.drawerText}>{p.text || p.prompt_id}</div>
                      <div style={styles.drawerPid} title={p.prompt_id}>
                        {p.prompt_id}
                      </div>
                      <div style={styles.drawerHint}>
                        {p.missing_row ? "sin fila en run" : "fila sin señal"} · tipo {p.type}
                      </div>
                    </button>
                  ))}
                  {!gapDetail.prompts.length && (
                    <p style={styles.drawerMeta}>No hay prompts en gap para este motor.</p>
                  )}
                </div>
              </>
            )}
          </aside>
        </div>
      )}

      {detailPromptId && (
        <PromptDetailDrawer
          promptId={detailPromptId}
          scope={scopeParams}
          onClose={() => setDetailPromptId(null)}
        />
      )}
    </>
  );
}

function TopicsLine() {
  const [text, setText] = useState<string>("");
  useEffect(() => {
    let cancelled = false;
    void api
      .topics()
      .then((res) => {
        if (cancelled) return;
        const line = (res.topics || [])
          .map((topic) => {
            return `${topic.label || topic.id} (${topic.prompt_count ?? 0})`;
          })
          .join(" · ");
        setText(line);
      })
      .catch(() => {
        if (!cancelled) setText("");
      });
    return () => {
      cancelled = true;
    };
  }, []);
  if (!text) return null;
  return <p style={{ margin: "8px 0", fontSize: 13 }}>Topics: {text}</p>;
}

const styles: Record<string, React.CSSProperties> = {
  note: {
    margin: 0,
    fontSize: 12,
    opacity: 0.7,
    background: "#fff8e1",
    border: `1px solid ${theme.gray300}`,
    borderRadius: 10,
    padding: "8px 12px",
  },
  chartLoading: { margin: 0, opacity: 0.6, fontSize: 13 },
  overlay: {
    position: "fixed" as const,
    inset: 0,
    background: "rgba(0,0,0,0.35)",
    display: "flex",
    justifyContent: "flex-end",
    zIndex: 200,
  },
  drawer: {
    width: "min(640px, 94vw)",
    height: "100%",
    background: theme.white,
    padding: 20,
    overflowY: "auto" as const,
    position: "relative" as const,
  },
  close: {
    position: "absolute" as const,
    top: 14,
    right: 14,
    border: "none",
    background: "transparent",
    fontSize: 18,
    cursor: "pointer",
  },
  drawerTitle: { margin: "0 0 6px", color: theme.green400 },
  drawerMeta: { margin: "4px 0", fontSize: 12, opacity: 0.75 },
  drawerList: { marginTop: 12, display: "grid", gap: 10 },
  drawerItemBtn: {
    border: `1px solid ${theme.gray300}`,
    borderRadius: 12,
    padding: 12,
    background: theme.gray100,
    textAlign: "left" as const,
    cursor: "pointer",
    fontFamily: theme.font,
    width: "100%",
  },
  drawerPid: {
    marginTop: 4,
    fontWeight: 500,
    fontSize: 11,
    letterSpacing: 0.4,
    opacity: 0.55,
    fontFamily: "ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace",
  },
  drawerText: { fontSize: 13, lineHeight: 1.4, fontWeight: 600 },
  drawerHint: { marginTop: 6, fontSize: 12, opacity: 0.7 },
  error: { color: "#b00020", margin: 0 },
};
