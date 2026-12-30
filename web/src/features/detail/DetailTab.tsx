import { useEffect, useState } from "react";
import { api } from "../../shared/api/api";
import { ScopeSelector, useDataScope } from "../../shared/DataScopeContext";
import { DataHealthStrip } from "../../shared/ui/DataHealthStrip";
import { KpiBar } from "../../shared/ui/KpiBar";
import { VisibilityDetail } from "../../shared/ui/VisibilityDetail";

export function DetailTab() {
  const { kpisScoped, compareData, scopeLabel, scopeParams, loading } = useDataScope();
  const [clusters, setClusters] = useState<Awaited<ReturnType<typeof api.promptClusters>>>([]);

  useEffect(() => {
    void api.promptClusters().then(setClusters);
  }, []);

  return (
    <>
      <ScopeSelector />
      <DataHealthStrip health={kpisScoped?.data_health} loading={loading} />
      <KpiBar kpis={kpisScoped} scopeLabel={scopeLabel} compareData={compareData} loading={loading} />
      <VisibilityDetail clusters={clusters} scope={scopeParams} />
    </>
  );
}
