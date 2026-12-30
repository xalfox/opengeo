import { useEffect, useMemo, useRef, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { api, type PresentationOverview } from "../../shared/api/api";
import { ScopeSelector, useDataScope } from "../../shared/DataScopeContext";
import { CompareTable } from "../../shared/ui/CompareTable";
import { DataHealthStrip } from "../../shared/ui/DataHealthStrip";
import { KpiBar } from "../../shared/ui/KpiBar";
import { PromptMoversBlock } from "../../shared/ui/PromptMoversBlock";
import { SectionTabs } from "../../shared/ui/SectionTabs";
import { WhatChangedBlock } from "../../shared/ui/WhatChangedBlock";
import { theme } from "../../shared/theme";
import { DirectionView } from "./DirectionView";
import { EngineCards } from "./EngineCards";
import { HealthBanner } from "./HealthBanner";
import { OperationalView } from "./OperationalView";
import { PrefixChips } from "./PrefixChips";
import { PresenceSection } from "./PresenceSection";
import { SeriesChart } from "./SeriesChart";

type Section = "resumen" | "direccion" | "operativa" | "presencia";

const SECTIONS: Array<{ id: Section; label: string }> = [
  { id: "resumen", label: "Resumen" },
  { id: "direccion", label: "Dirección" },
  { id: "operativa", label: "Operativa" },
  { id: "presencia", label: "Presencia" },
];

/**
 * Visibilidad única: presentación por motor (marca aparte, denominador propio)
 * más el scope compartido con Hoy y Detalle, gaps de presencia y cuota de citas.
 */
export function PresentationTab() {
  const [searchParams] = useSearchParams();
  const periodParam = searchParams.get("period") || undefined;
  const {
    scopeParams,
    scopeLabel,
    scopeMode,
    kpisScoped,
    kpisWeek,
    compareData,
    allowPartial,
    loading: scopeLoading,
    error: scopeError,
    setScopeMode,
  } = useDataScope();
  const [section, setSection] = useState<Section>("resumen");
  const [prefix, setPrefix] = useState("");
  const [overview, setOverview] = useState<PresentationOverview | null>(null);
  const [periodKpis, setPeriodKpis] = useState<typeof kpisScoped>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [annotations, setAnnotations] = useState<{ id: number; week?: string; note: string; kind: string }[]>([]);
  const annotationsFetched = useRef(false);

  // URL ?period= wins over DataScope default (Ronda 6 R4).
  const scopeWeek = periodParam || kpisScoped?.week || undefined;
  const isCompare = scopeMode === "compare";
  const displayKpis = periodParam ? periodKpis ?? kpisScoped : kpisScoped;
  const displayLabel = useMemo(() => {
    if (periodParam) return `Periodo ${periodParam}`;
    return scopeLabel;
  }, [periodParam, scopeLabel]);

  useEffect(() => {
    if (!periodParam) {
      setPeriodKpis(null);
      return;
    }
    // When sharing ?period=, switch scope to week mode so header/KPIs stay aligned.
    if (scopeMode === "latest_run" || scopeMode === "latest_available") {
      setScopeMode("week");
    }
    let cancelled = false;
    (async () => {
      try {
        const k = await api.kpis({ week: periodParam });
        if (!cancelled) setPeriodKpis(k);
      } catch {
        if (!cancelled) setPeriodKpis(null);
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [periodParam, scopeMode, setScopeMode]);

  useEffect(() => {
    let cancelled = false;
    (async () => {
      try {
        setLoading(true);
        const d = await api.presentationOverview({
          week: periodParam && periodParam.includes("-W") ? periodParam : undefined,
          period: periodParam,
          prefix: prefix || undefined,
        });
        if (!cancelled) {
          setOverview(d);
          setError(null);
        }
      } catch (e) {
        if (!cancelled) {
          setError(e instanceof Error ? e.message : "Error cargando resumen");
          setOverview(null);
        }
      } finally {
        if (!cancelled) setLoading(false);
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [prefix, scopeWeek, periodParam]);

  // Load annotations once for chart markers (F6.3)
  useEffect(() => {
    if (annotationsFetched.current) return;
    annotationsFetched.current = true;
    void api.annotations().then((res) => setAnnotations(res.items || [])).catch(() => null);
  }, []);

  const week = periodParam || scopeWeek || overview?.week || kpisWeek?.week || null;

  return (
    <>
      <ScopeSelector />
      <DataHealthStrip health={kpisScoped?.data_health} loading={scopeLoading} />
      <KpiBar
        kpis={displayKpis}
        scopeLabel={displayLabel}
        compareData={compareData}
        loading={scopeLoading && !periodParam}
      />
      {isCompare && <CompareTable compare={compareData} loading={scopeLoading} />}
      {!isCompare &&
        (periodParam || scopeMode === "latest_run" || scopeMode === "latest_available" || scopeMode === "week") && (
        <>
          <WhatChangedBlock allowPartial={allowPartial} enabled />
          <PromptMoversBlock allowPartial={allowPartial} enabled />
        </>
      )}

      <SectionTabs
        label="Secciones de visibilidad"
        value={section}
        tabs={SECTIONS}
        onChange={setSection}
      />

      {section !== "direccion" && section !== "presencia" && (
        <PrefixChips value={prefix} onChange={setPrefix} />
      )}

      {(error || scopeError) && <p style={styles.error}>{error || scopeError}</p>}

      {section === "resumen" && (
        <>
          <HealthBanner health={overview?.health ?? null} loading={loading} extra="Vista: resumen" />
          {overview?.gap_definition && (
            <p style={styles.gapNote}>
              {overview.gap_vs_rival_pp != null ? (
                <>
                  Gap de cuota {overview.week ? `en ${overview.week}` : ""}:{" "}
                  {((overview.gap_vs_rival_pp as number) > 0 ? "+" : "") +
                    Number(overview.gap_vs_rival_pp).toFixed(1)}{" "}
                  pp
                  {overview.sample_n ? ` · n ${overview.sample_n}` : ""}.{" "}
                  {overview.gap_definition}
                </>
              ) : (
                <>Sin gap vs rival tracked{overview.week ? ` en ${overview.week}` : ""}.</>
              )}
            </p>
          )}
          {loading && !overview && <p style={styles.loading}>Cargando resumen…</p>}
          {overview && !overview.engines.length && !loading && (
            <p style={styles.loading}>
              Sin datos para esta selección{overview.week ? ` (semana ${overview.week})` : ""}.
            </p>
          )}
          <EngineCards engines={overview?.engines ?? []} variant="non_brand" />
          <EngineCards engines={overview?.engines ?? []} variant="brand" />
          <SeriesChart
            prefix={prefix}
            throughWeek={week}
            annotations={annotations}
          />
        </>
      )}

      {section === "direccion" && <DirectionView week={week} />}
      {section === "operativa" && <OperationalView week={week} prefix={prefix} />}
      {section === "presencia" && (
        <PresenceSection scopeParams={scopeParams} scopeLabel={scopeLabel} enabled={!isCompare} />
      )}
      {section === "presencia" && isCompare && (
        <p style={styles.loading}>
          Los gaps de presencia pertenecen a una corrida. Elige una semana o la última completa.
        </p>
      )}
    </>
  );
}

const styles: Record<string, React.CSSProperties> = {
  error: { margin: 0, color: theme.danger },
  loading: { margin: 0, opacity: 0.6, fontSize: 13 },
  gapNote: {
    margin: 0,
    fontSize: 13,
    lineHeight: 1.45,
    background: theme.gray100,
    border: `1px solid ${theme.gray300}`,
    borderRadius: 10,
    padding: "8px 12px",
  },
};
