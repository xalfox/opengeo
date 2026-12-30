import { useCallback, useEffect, useState } from "react";
import {
  api,
  type ClusterCatalog,
  type Competitor,
  type CompetitorKpis,
  type CompetitorMultiSeries,
  type RivalPlaybook,
} from "../../shared/api/api";
import { asArray } from "../../shared/api/normalize";
import { useAuth } from "../../shared/auth/AuthContext";
import { ErrorBanner } from "../../shared/ui/ErrorBanner";
import { AnnotationsStrip } from "../../shared/ui/AnnotationsStrip";
import { buttonClass } from "../../shared/ui/Button";
import { PageToolbar } from "../../shared/ui/PageToolbar";
import { SavedViewsBar } from "../../shared/ui/SavedViewsBar";
import { CompetitorAddForm } from "./CompetitorAddForm";
import { CompetitorDetailDrawer } from "./CompetitorDetailDrawer";
import { CompetitorDiscoveredInbox } from "./CompetitorDiscoveredInbox";
import { CompetitorDiscoverPanel } from "./CompetitorDiscoverPanel";
import { CompetitorKpiCards } from "./CompetitorKpiCards";
import { CompetitorMonitorTable } from "./CompetitorMonitorTable";
import { CompetitorMultiSeriesChart } from "./CompetitorMultiSeriesChart";
import { RivalPlaybookPanel } from "./RivalPlaybookPanel";

type SentimentData = { status: string; classified: number; by_engine: { engine?: string; sentiment?: string; n?: number }[] };

export function CompetitorsTab() {
  const { can } = useAuth();
  const canMutate = can("mutate_competitors");
  const [clusters, setClusters] = useState<ClusterCatalog[]>([]);
  const [tracked, setTracked] = useState<Competitor[]>([]);
  const [kpis, setKpis] = useState<CompetitorKpis | null>(null);
  const [series, setSeries] = useState<CompetitorMultiSeries | null>(null);
  const [playbook, setPlaybook] = useState<RivalPlaybook | null>(null);
  const [sentiment, setSentiment] = useState<SentimentData | null>(null);
  const [annotations, setAnnotations] = useState<{ id: number; week?: string; note: string; kind: string }[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [selectedDomain, setSelectedDomain] = useState<string | null>(null);
  const [showResearch, setShowResearch] = useState(false);
  const [inboxKey, setInboxKey] = useState(0);
  const [loading, setLoading] = useState(true);
  const [kpisLoading, setKpisLoading] = useState(true);

  const loadTracked = useCallback(async () => {
    try {
      const t = await api.competitors("tracked");
      setTracked(asArray<Competitor>(t));
      setError(null);
    } catch (e) {
      const msg = e instanceof Error ? e.message : "Error cargando competidores";
      setError(msg);
    } finally {
      setLoading(false);
    }
  }, []);

  const loadContext = useCallback(async () => {
    try {
      const [cat, k, multi, pb, sent, ann] = await Promise.all([
        api.promptClusters(),
        api.competitorKpis().catch(() => null),
        api.competitorMultiSeries({ weeks: 8 }).catch(() => null),
        api.competitorPlaybook({ limit: 40 }).catch(() => null),
        api.sentiment().catch(() => ({ status: "unclassified", classified: 0, by_engine: [] })),
        api.annotations().catch(() => ({ items: [] })),
      ]);
      setClusters(asArray<ClusterCatalog>(cat));
      if (k) setKpis(k);
      if (multi) setSeries(multi);
      if (pb) setPlaybook(pb);
      setSentiment(sent);
      setAnnotations((ann as { items: { id: number; week?: string; note: string; kind: string }[] }).items || []);
    } catch {
      /* Tracked rows paint on their own; charts fill in when the cache is warm. */
    } finally {
      setKpisLoading(false);
    }
  }, []);

  const load = useCallback(async () => {
    await Promise.all([loadTracked(), loadContext()]);
  }, [loadTracked, loadContext]);

  useEffect(() => {
    void load();
  }, [load]);

  const clusterIds = asArray<ClusterCatalog>(clusters).map((c) => c.id);

  return (
    <div style={styles.page}>
      <AnnotationsStrip />
      {error && (
        <ErrorBanner
          message={
            error.includes("tardó demasiado") || error.includes("calculándose") || error.includes("504")
              ? "Competidores tarda en responder (cache fría). Reintenta en unos segundos."
              : "No se pudieron cargar los competidores. Revisa la conexión e inténtalo de nuevo."
          }
          onRetry={() => {
            void load();
            setInboxKey((k) => k + 1);
          }}
        />
      )}

      <PageToolbar>
        <a href={api.competitorsExportUrl("tracked")} className={buttonClass("secondary")} download>
          CSV trackeados
        </a>
        <a href={api.competitorsExportUrl()} className={buttonClass("secondary")} download>
          CSV completo
        </a>
      </PageToolbar>
      <SavedViewsBar
        scope="competitors"
        filters={{ status: "tracked" }}
        onApply={() => {
          /* filtros de trackeados son fijos en esta vista; la vista guarda el alcance */
        }}
      />

      <div style={styles.toolbar}>
        <CompetitorKpiCards kpis={kpis}  loading={kpisLoading} />
      </div>

      <SentimentBlock data={sentiment} />
      <CompetitorMultiSeriesChart data={series} annotations={annotations} />
      <RivalPlaybookPanel playbook={playbook} />

      <CompetitorMonitorTable
        items={asArray(tracked)}
        statusFilter="tracked"
        clusterFilter=""
        onStatusFilter={() => {}}
        onClusterFilter={() => {}}
        clusters={[]}
        onSelect={setSelectedDomain}
        onChanged={() => void load()}
        hideFilters
        title="Trackeados"
        readOnly={!canMutate}
        loading={loading}
      />

      <CompetitorDiscoveredInbox
        key={inboxKey}
        onSelect={setSelectedDomain}
        onChanged={() => void load()}
        clusterOptions={clusterIds}
        readOnly={!canMutate}
      />

      {canMutate && <CompetitorAddForm onCreated={() => void load()} />}

      {canMutate && (
        <section style={styles.researchToggle}>
          <button type="button" style={styles.toggleBtn} onClick={() => setShowResearch((v) => !v)}>
            {showResearch ? "Ocultar investigación" : "Investigar competidores (avanzado)"}
          </button>
        </section>
      )}
      {canMutate && showResearch && (
        <CompetitorDiscoverPanel clusters={asArray(clusters)} onConfirmed={() => void load()} />
      )}

      {selectedDomain && (
        <CompetitorDetailDrawer
          domain={selectedDomain}
          onClose={() => setSelectedDomain(null)}
          onChanged={() => void load()}
          readOnly={!canMutate}
        />
      )}
    </div>
  );
}

function SentimentBlock({ data }: { data: SentimentData | null }) {
  return (
    <section style={{ border: "1px solid #C8D1CD", borderRadius: 8, padding: 12 }}>
      <h3 style={{ margin: "0 0 8px" }}>Sentimiento de menciones</h3>
      {!data || data.status === "unclassified" || data.classified === 0 ? (
        <p style={{ margin: 0 }}>Sin clasificar. Se rellena tras una corrida si OpenRouter está configurado.</p>
      ) : (
        <ul>
          {data.by_engine.map((row) => (
            <li key={`${row.engine}-${row.sentiment}`}>
              {row.engine} · {row.sentiment} · {row.n}
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}

const styles: Record<string, React.CSSProperties> = {
  page: { display: "grid", gap: 16 },
  toolbar: { display: "grid", gap: 8 },
  csv: { fontSize: 13, color: "#2a7a5a", textDecoration: "none" },
  researchToggle: { display: "flex", justifyContent: "flex-start" },
  toggleBtn: {
    border: "1px solid #C8D1CD",
    background: "#fff",
    borderRadius: 8,
    padding: "8px 14px",
    cursor: "pointer",
    fontFamily: "'Inter', sans-serif",
    fontSize: 13,
  },
};
