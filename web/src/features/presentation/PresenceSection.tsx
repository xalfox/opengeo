import { Suspense, lazy, useEffect, useState } from "react";
import { Link } from "react-router-dom";
import {
  api,
  type ClusterSummary,
  type Competitor,
  type GapPrompts,
  type GapRow,
} from "../../shared/api/api";
import { useAuth } from "../../shared/auth/AuthContext";
import type { ScopeParams } from "../../shared/DataScopeContext";
import { theme } from "../../shared/theme";
import { PromptDetailDrawer } from "../../shared/ui/VisibilityDetail";
import { CompetitorsSummary } from "../visibility/CompetitorsSummary";
import { GapsTable } from "../visibility/GapsTable";

const SerpSovChart = lazy(() =>
  import("../visibility/SerpSovChart").then((m) => ({ default: m.SerpSovChart })),
);

type Props = {
  scopeParams: ScopeParams;
  scopeLabel: string;
  enabled: boolean;
};

export function PresenceSection({ scopeParams, scopeLabel, enabled }: Props) {
  const { can } = useAuth();
  const [gaps, setGaps] = useState<GapRow[]>([]);
  const [gapsLoading, setGapsLoading] = useState(false);
  const [tracked, setTracked] = useState<Competitor[]>([]);
  const [discovered, setDiscovered] = useState<Competitor[]>([]);
  const [clusters, setClusters] = useState<ClusterSummary[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [gapDetail, setGapDetail] = useState<GapPrompts | null>(null);
  const [gapLoading, setGapLoading] = useState(false);
  const [detailPromptId, setDetailPromptId] = useState<string | null>(null);

  useEffect(() => {
    (async () => {
      try {
        const [c, t, d] = await Promise.all([
          api.clusters(),
          api.competitors("tracked"),
          api.newCompetitors(50),
        ]);
        setClusters(Array.isArray(c) ? c : []);
        setTracked(Array.isArray(t) ? t : []);
        setDiscovered(Array.isArray(d?.items) ? d.items : []);
      } catch (e) {
        setError(e instanceof Error ? e.message : "Error cargando competidores");
      }
    })();
  }, []);

  useEffect(() => {
    if (!enabled) {
      setGaps([]);
      return;
    }
    (async () => {
      try {
        setGapsLoading(true);
        const g = await api.gaps(0.3, scopeParams);
        setGaps(Array.isArray(g) ? g : []);
      } catch (e) {
        setError(e instanceof Error ? e.message : "Error cargando gaps de presencia");
        setGaps([]);
      } finally {
        setGapsLoading(false);
      }
    })();
  }, [enabled, scopeParams]);

  if (!enabled) return null;

  return (
    <>
      {error && <p style={styles.error}>{error}</p>}
      <p style={styles.note}>
        <Link to="/competitors">Competidores</Link>
        {" · "}
        cuota de voz y lista tracked viven en Mercado. Aquí solo el atajo y los gaps de presencia.
      </p>
      <Suspense fallback={<p style={styles.note}>Cargando SoV SERP…</p>}>
        <SerpSovChart clusters={clusters} />
      </Suspense>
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
                  setError(e instanceof Error ? e.message : "Error siguiendo competidor");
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
              title: `Gap de presencia: ${g.cluster}/${g.engine}`,
              action: `Cerrar gap de presencia en ${g.cluster} · ${g.engine}${
                g.top_competitor ? ` frente a ${g.top_competitor}` : ""
              }.`,
              source_run_id: detail.run_id ?? undefined,
              notes: `Manual desde gaps de presencia · presence=${g.presence_rate}`,
            });
          } catch (e) {
            setError(e instanceof Error ? e.message : "Error creando oportunidad");
          }
        }}
      />
      <CompetitorsSummary tracked={tracked} discovered={discovered} />
      {(gapLoading || gapDetail) && (
        <div style={styles.overlay} onClick={() => setGapDetail(null)}>
          <aside style={styles.drawer} onClick={(e) => e.stopPropagation()}>
            <button type="button" style={styles.close} onClick={() => setGapDetail(null)}>
              ✕
            </button>
            <h3 style={styles.drawerTitle}>Prompts sin presencia</h3>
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
                      <div>{p.text || p.prompt_id}</div>
                    </button>
                  ))}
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

const styles: Record<string, React.CSSProperties> = {
  error: { margin: 0, color: theme.danger },
  note: { margin: 0, fontSize: 13, opacity: 0.75 },
  overlay: {
    position: "fixed",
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
    overflowY: "auto",
    position: "relative",
  },
  close: {
    position: "absolute",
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
    textAlign: "left",
    cursor: "pointer",
    fontFamily: theme.font,
    width: "100%",
  },
};
