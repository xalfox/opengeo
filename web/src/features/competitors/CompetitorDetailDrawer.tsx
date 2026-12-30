import { Suspense, lazy, useEffect, useState } from "react";
import {
  api,
  type CompetitorDetail,
  type ClusterEngine,
} from "../../shared/api/api";
import { formatPromptLabel } from "../../shared/prompts";
import { PromptDetailDrawer } from "../../shared/ui/VisibilityDetail";
import { theme } from "../../shared/theme";

const CompetitorSovChart = lazy(() =>
  import("./CompetitorSovChart").then((m) => ({ default: m.CompetitorSovChart })),
);

type Props = {
  domain: string;
  onClose: () => void;
  onChanged?: () => void;
  readOnly?: boolean;
};

export function CompetitorDetailDrawer({ domain, onClose, onChanged, readOnly = false }: Props) {
  const [detail, setDetail] = useState<CompetitorDetail | null>(null);
  const [sov, setSov] = useState<ClusterEngine[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [rename, setRename] = useState("");
  const [clusterFilter, setClusterFilter] = useState("");
  const [engineFilter, setEngineFilter] = useState("");
  const [promptId, setPromptId] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    (async () => {
      try {
        setBusy(true);
        const [d, s] = await Promise.all([
          api.competitorDetail(domain, 12),
          api.sov({ weeks: 12 }),
        ]);
        if (cancelled) return;
        setDetail(d);
        setSov(s);
        setRename(d.competitor.name || "");
      } catch (e) {
        if (!cancelled) setError(e instanceof Error ? e.message : "Error cargando detalle");
      } finally {
        if (!cancelled) setBusy(false);
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [domain]);

  const c = detail?.competitor;
  const clusters = c?.clusters ?? [];
  const brandCompare = sov.filter(
    (row) => !clusters.length || clusters.includes(row.cluster),
  );

  async function setStatus(status: string) {
    try {
      setBusy(true);
      await api.updateCompetitor(domain, { status, name: rename || undefined });
      const d = await api.competitorDetail(domain, 12);
      setDetail(d);
      onChanged?.();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Error actualizando");
    } finally {
      setBusy(false);
    }
  }

  async function saveName() {
    if (!c) return;
    try {
      setBusy(true);
      await api.updateCompetitor(domain, { status: c.status, name: rename || undefined });
      const d = await api.competitorDetail(domain, 12);
      setDetail(d);
      onChanged?.();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Error renombrando");
    } finally {
      setBusy(false);
    }
  }

  return (
    <>
      <div style={styles.overlay} onClick={onClose}>
        <aside style={styles.drawer} onClick={(e) => e.stopPropagation()}>
          <button style={styles.close} onClick={onClose} type="button">
            ✕
          </button>
          <h2 style={styles.title}>{c?.name || domain}</h2>
          <p style={styles.meta}>{domain}</p>
          {error && <p style={styles.error}>{error}</p>}
          {busy && !detail && <p style={styles.meta}>Cargando…</p>}

          {c && (
            <>
              <div style={styles.kpis}>
                <div style={styles.kpi}>
                  <span style={styles.kpiLabel}>Citas</span>
                  <strong>{c.citations ?? 0}</strong>
                </div>
                <div style={styles.kpi}>
                  <span style={styles.kpiLabel}>Avg share</span>
                  <strong>{((c.avg_share ?? 0) * 100).toFixed(1)}%</strong>
                </div>
                <div style={styles.kpi}>
                  <span style={styles.kpiLabel}>Status</span>
                  <strong>{c.status}</strong>
                </div>
                <div style={styles.kpi}>
                  <span style={styles.kpiLabel}>Visto</span>
                  <strong style={{ fontSize: 12 }}>
                    {c.first_seen ?? "—"} → {c.last_seen ?? "—"}
                  </strong>
                </div>
              </div>

              {!!clusters.length && (
                <p style={styles.meta}>Clusters: {clusters.join(", ")}</p>
              )}

              {!readOnly && (
              <div style={styles.row}>
                <input
                  style={styles.input}
                  value={rename}
                  onChange={(e) => setRename(e.target.value)}
                  placeholder="Nombre display"
                />
                <button type="button" style={styles.btn} onClick={() => void saveName()} disabled={busy}>
                  Renombrar
                </button>
              </div>
              )}
              {!readOnly && (
              <div style={styles.actions}>
                {c.status !== "tracked" && (
                  <button type="button" style={styles.btnPrimary} onClick={() => void setStatus("tracked")} disabled={busy}>
                    Trackear
                  </button>
                )}
                {c.status !== "ignored" && (
                  <button type="button" style={styles.btn} onClick={() => void setStatus("ignored")} disabled={busy}>
                    Ignorar
                  </button>
                )}
                {c.status === "ignored" && (
                  <button type="button" style={styles.btn} onClick={() => void setStatus("discovered")} disabled={busy}>
                    Restaurar
                  </button>
                )}
              </div>
              )}

              <Suspense fallback={<p style={{ opacity: 0.6, fontSize: 13 }}>Cargando gráfico…</p>}>
                <CompetitorSovChart
                  series={detail?.series ?? []}
                  cluster={clusterFilter}
                  engine={engineFilter}
                  onClusterChange={setClusterFilter}
                  onEngineChange={setEngineFilter}
                />
              </Suspense>

              {!!brandCompare.length && (
                <section style={{ marginTop: 16 }}>
                  <h3 style={styles.sub}>La marca en los mismos clusters</h3>
                  <ul style={styles.list}>
                    {brandCompare.slice(0, 8).map((row) => (
                      <li key={`${row.week}-${row.cluster}-${row.engine}`}>
                        {row.week} · {row.cluster} · {row.engine}:{" "}
                        {((row.presence_rate ?? 0) * 100).toFixed(1)}%
                      </li>
                    ))}
                  </ul>
                </section>
              )}

              <section style={{ marginTop: 16 }}>
                <h3 style={styles.sub}>Menciones en prompts</h3>
                <div style={styles.list}>
                  {(detail?.mentions ?? []).map((m, i) => (
                    <button
                      key={`${m.prompt_id}-${m.engine}-${i}`}
                      type="button"
                      style={styles.mentionBtn}
                      onClick={() => setPromptId(m.prompt_id)}
                    >
                      <div style={styles.mentionText}>{formatPromptLabel(m)}</div>
                      <div style={styles.pid} title={m.prompt_id}>
                        {m.prompt_id}
                      </div>
                      <div style={styles.meta}>
                        {m.source_type} · {m.engine} · {m.cluster} · {m.snapshot_date}
                      </div>
                    </button>
                  ))}
                  {!detail?.mentions?.length && (
                    <p style={styles.meta}>Sin menciones registradas.</p>
                  )}
                </div>
              </section>
            </>
          )}
        </aside>
      </div>
      {promptId && (
        <PromptDetailDrawer promptId={promptId} scope={{}} onClose={() => setPromptId(null)} />
      )}
    </>
  );
}

const styles: Record<string, React.CSSProperties> = {
  overlay: {
    position: "fixed",
    inset: 0,
    background: "rgba(0,0,0,0.35)",
    display: "flex",
    justifyContent: "flex-end",
    zIndex: 200,
  },
  drawer: {
    width: "min(720px, 96vw)",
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
  title: { margin: "0 32px 4px 0", color: theme.green400 },
  meta: { margin: "4px 0", fontSize: 12, opacity: 0.75 },
  error: { color: "#b00020", margin: "8px 0" },
  kpis: { display: "grid", gridTemplateColumns: "repeat(4, 1fr)", gap: 8, margin: "12px 0" },
  kpi: {
    background: theme.gray100,
    borderRadius: 10,
    padding: 10,
    display: "grid",
    gap: 4,
  },
  kpiLabel: { fontSize: 11, opacity: 0.7 },
  row: { display: "flex", gap: 8, marginTop: 8 },
  input: {
    flex: 1,
    padding: "8px 10px",
    borderRadius: 8,
    border: `1px solid ${theme.gray300}`,
    fontFamily: theme.font,
  },
  actions: { display: "flex", gap: 8, marginTop: 8, flexWrap: "wrap" },
  btn: {
    border: `1px solid ${theme.gray300}`,
    background: theme.white,
    borderRadius: 8,
    padding: "8px 12px",
    cursor: "pointer",
    fontFamily: theme.font,
  },
  btnPrimary: {
    border: "none",
    background: theme.lime300,
    color: theme.black,
    borderRadius: 8,
    padding: "8px 12px",
    cursor: "pointer",
    fontWeight: 600,
    fontFamily: theme.font,
  },
  sub: { margin: "0 0 8px", color: theme.green400, fontSize: 15 },
  list: { display: "grid", gap: 8, listStyle: "none", padding: 0, margin: 0 },
  mentionBtn: {
    textAlign: "left",
    border: `1px solid ${theme.gray300}`,
    borderRadius: 10,
    padding: 10,
    background: theme.gray100,
    cursor: "pointer",
    fontFamily: theme.font,
    width: "100%",
  },
  pid: {
    marginTop: 4,
    fontWeight: 500,
    fontSize: 11,
    opacity: 0.55,
    fontFamily: "ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace",
  },
  mentionText: { fontSize: 13, lineHeight: 1.35, fontWeight: 600 },
};
