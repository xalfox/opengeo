import { useCallback, useEffect, useMemo, useState } from "react";
import { adminApi, api, type AdminConfig, type AdminStatus } from "../../shared/api/api";
import { WarningBanner, type StructuredWarning } from "../../shared/ui/WarningBanner";
import { SectionTabs } from "../../shared/ui/SectionTabs";
import { theme } from "../../shared/theme";
import { useAuth } from "../../shared/auth/AuthContext";
import { MarketsCard } from "./MarketsCard";
import { UsersAdminPanel } from "./UsersAdminPanel";
import { ApiMcpDocsTab } from "./ApiMcpDocsTab";
import { DataTable } from "../../shared/ui/DataTable";
import { ErrorBoundary } from "../../shared/ui/ErrorBoundary";

const ADMIN_KEY_STORAGE = "aeo_admin_key";

type SettingsTab = "ops" | "api";

const STATUS_LABEL: Record<string, string> = {
  running: "En curso",
  ok: "Completada",
  partial: "Parcial",
  error: "Error",
  aborted_budget: "Abortada (budget)",
};

export function SettingsPanel() {
  const { isAdmin } = useAuth();
  const [status, setStatus] = useState<AdminStatus | null>(null);
  const [config, setConfig] = useState<AdminConfig | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [message, setMessage] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [testingDfs, setTestingDfs] = useState(false);
  const [savingConfig, setSavingConfig] = useState(false);
  const [savingCreds, setSavingCreds] = useState(false);

  const [adminKey, setAdminKey] = useState(() => sessionStorage.getItem(ADMIN_KEY_STORAGE) ?? "");
  const [dfsLogin, setDfsLogin] = useState("");
  const [dfsPassword, setDfsPassword] = useState("");

  const [budgetMonthly, setBudgetMonthly] = useState("");
  const [budgetWeekly, setBudgetWeekly] = useState("");
  const [budgetDaily, setBudgetDaily] = useState("");
  const [cronWeekly, setCronWeekly] = useState("");
  const [cronMonthlyPrimary, setCronMonthlyPrimary] = useState("");
  const [cronMonthlyFallback, setCronMonthlyFallback] = useState("");
  const [serpMethod, setSerpMethod] = useState("standard");
  const [llmModel, setLlmModel] = useState("gpt-4o");
  const [slackWebhook, setSlackWebhook] = useState("");
  const [alertEmailTo, setAlertEmailTo] = useState("");
  const [smtpHost, setSmtpHost] = useState("");
  const [smtpPort, setSmtpPort] = useState("587");
  const [smtpUser, setSmtpUser] = useState("");
  const [smtpPassword, setSmtpPassword] = useState("");
  const [alertEmailFrom, setAlertEmailFrom] = useState("");
  const [alertSovDrop, setAlertSovDrop] = useState("5");
  const [alertRivalRise, setAlertRivalRise] = useState("5");
  const [alertCoverageMin, setAlertCoverageMin] = useState("0.9");
  const [alertDfsErrors, setAlertDfsErrors] = useState("1");
  const [alertBudgetPct, setAlertBudgetPct] = useState("80");
  const [vpSovTarget, setVpSovTarget] = useState("0.12");
  const [vpSovExtraMile, setVpSovExtraMile] = useState("0.18");
  const [vpWindowWeeks, setVpWindowWeeks] = useState("8");
  const [gapExcluded, setGapExcluded] = useState<string[]>([]);
  const [gapDenylist, setGapDenylist] = useState<string[]>([]);
  const [gapExcludeDraft, setGapExcludeDraft] = useState("");
  const [savingGapExclude, setSavingGapExclude] = useState(false);
  const [authDomains, setAuthDomains] = useState("example.com");
  const [authSessionDays, setAuthSessionDays] = useState("14");
  const [savingAuthConfig, setSavingAuthConfig] = useState(false);
  const [tab, setTab] = useState<SettingsTab>("ops");
  const [apiKeyDraft, setApiKeyDraft] = useState("");
  const [apiKeyPlain, setApiKeyPlain] = useState<string | null>(null);
  const [apiKeyBusy, setApiKeyBusy] = useState(false);
  const [apiKeyCopied, setApiKeyCopied] = useState(false);

  const load = useCallback(async () => {
    try {
      setError(null);
      const [st, cfg, excluded] = await Promise.all([
        adminApi.status(),
        adminApi.config(),
        api.gapExcludedDomains().catch(() => null),
      ]);
      setStatus(st);
      setConfig(cfg);
      if (excluded) {
        setGapExcluded(excluded.from_config ?? []);
        setGapDenylist(excluded.from_denylist ?? []);
      }
      const c = cfg.config;
      setBudgetMonthly(String(c.monthly_budget_usd?.value ?? st.costs.monthly_budget_usd));
      setBudgetWeekly(String(c.weekly_budget_eur?.value ?? st.costs.weekly_budget_eur));
      setBudgetDaily(String(c.daily_budget_eur?.value ?? st.costs.daily_budget_eur));
      setCronWeekly(
        String(c.run_cron_weekly?.value ?? st.cron.weekly ?? "0 6 * * 1"),
      );
      setCronMonthlyPrimary(
        String(c.run_cron_monthly_primary?.value ?? st.cron.monthly_primary ?? "0 6 28-31 * *"),
      );
      setCronMonthlyFallback(
        String(c.run_cron_monthly_fallback?.value ?? st.cron.monthly_fallback ?? "0 6 1 * *"),
      );
      setSerpMethod(String(c.serp_method?.value ?? st.costs.unit_costs.serp_method));
      setLlmModel(String(c.llm_reformulate_model?.value ?? "gpt-4o"));
      setSlackWebhook("");
      setAlertEmailTo(String(c.alert_email_to?.value ?? ""));
      setAlertEmailFrom(String(c.alert_email_from?.value ?? ""));
      setAlertSovDrop(String(c.alert_sov_drop_pp?.value ?? "5"));
      setAlertRivalRise(String(c.alert_rival_rise_pp?.value ?? "5"));
      setAlertCoverageMin(String(c.alert_coverage_min?.value ?? "0.9"));
      setAlertDfsErrors(String(c.alert_dfs_errors?.value ?? "1"));
      setAlertBudgetPct(String(c.alert_budget_pct?.value ?? "80"));
      setVpSovTarget(String(c.vp_sov_target?.value ?? "0.12"));
      setVpSovExtraMile(String(c.vp_sov_extra_mile?.value ?? "0.18"));
      setVpWindowWeeks(String(c.vp_window_weeks?.value ?? "8"));
      setSmtpHost(String(c.smtp_host?.value ?? ""));
      setSmtpPort(String(c.smtp_port?.value ?? 587));
      setSmtpUser(String(c.smtp_user?.value ?? ""));
      setSmtpPassword("");
      const domainsVal = c.auth_allowed_domains?.value;
      if (Array.isArray(domainsVal)) setAuthDomains(domainsVal.join(", "));
      else if (domainsVal != null) setAuthDomains(String(domainsVal));
      setAuthSessionDays(String(c.auth_session_days?.value ?? 14));
    } catch (e) {
      setError(e instanceof Error ? e.message : "Error cargando configuración");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  function persistAdminKey(value: string) {
    setAdminKey(value);
    if (value.trim()) sessionStorage.setItem(ADMIN_KEY_STORAGE, value.trim());
    else sessionStorage.removeItem(ADMIN_KEY_STORAGE);
  }

  async function handleTestDfs(useForm = false) {
    setTestingDfs(true);
    setError(null);
    setMessage(null);
    try {
      const res = await adminApi.testDfs(
        useForm && dfsLogin && dfsPassword
          ? { login: dfsLogin, password: dfsPassword }
          : undefined,
      );
      if (res.ok) {
        setMessage(
          `Conexión OK · login ${res.login_masked}${res.balance_usd != null ? ` · saldo $${res.balance_usd.toFixed(2)}` : ""}`,
        );
      } else {
        setError(res.error ?? "Error de autenticación DataForSEO");
      }
    } catch (e) {
      setError(e instanceof Error ? e.message : "Error probando DataForSEO");
    } finally {
      setTestingDfs(false);
    }
  }

  async function handleSaveCredentials() {
    if (!dfsLogin.trim() || !dfsPassword.trim()) {
      setError("Introduce email y API password de DataForSEO");
      return;
    }
    setSavingCreds(true);
    setError(null);
    setMessage(null);
    try {
      const res = await adminApi.updateDfsCredentials(
        { login: dfsLogin.trim(), password: dfsPassword.trim() },
        adminKey || undefined,
      );
      setMessage(`Credenciales guardadas (${res.login_masked})`);
      setDfsPassword("");
      await load();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Error guardando credenciales");
    } finally {
      setSavingCreds(false);
    }
  }

  async function handleSaveConfig() {
    setSavingConfig(true);
    setError(null);
    setMessage(null);
    try {
      const payload: Record<string, string | number> = {
          monthly_budget_usd: Number(budgetMonthly),
          weekly_budget_eur: Number(budgetWeekly),
          daily_budget_eur: Number(budgetDaily),
          run_cron_weekly: cronWeekly.trim(),
          run_cron_monthly_primary: cronMonthlyPrimary.trim(),
          run_cron_monthly_fallback: cronMonthlyFallback.trim(),
          serp_method: serpMethod as "live" | "standard",
          llm_reformulate_model: llmModel.trim(),
          alert_email_to: alertEmailTo.trim(),
          alert_email_from: alertEmailFrom.trim(),
          alert_sov_drop_pp: Number(alertSovDrop) || 5,
          alert_rival_rise_pp: Number(alertRivalRise) || 5,
          alert_coverage_min: Number(alertCoverageMin) || 0.9,
          alert_dfs_errors: Number(alertDfsErrors) || 1,
          alert_budget_pct: Number(alertBudgetPct) || 80,
          vp_sov_target: Number(vpSovTarget) || 0.12,
          vp_sov_extra_mile: Number(vpSovExtraMile) || 0.18,
          vp_window_weeks: Number(vpWindowWeeks) || 8,
          smtp_host: smtpHost.trim(),
          smtp_port: Number(smtpPort) || 587,
          smtp_user: smtpUser.trim(),
        };
      if (slackWebhook.trim()) payload.slack_webhook_url = slackWebhook.trim();
      if (smtpPassword.trim()) payload.smtp_password = smtpPassword.trim();
      const res = await adminApi.patchConfig(payload, adminKey || undefined);
      setMessage(
        res.schedule_reloaded
          ? "Configuración guardada. Crons aplicados (supercronic recargado)."
          : res.requires_restart
            ? "Configuración guardada. Los crons se aplicarán al reiniciar el contenedor si la recarga falló."
            : "Configuración guardada.",
      );
      await load();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Error guardando configuración");
    } finally {
      setSavingConfig(false);
    }
  }

  async function handleSaveAuthConfig(domains: string, days: string) {
    setSavingAuthConfig(true);
    setError(null);
    setMessage(null);
    try {
      await adminApi.patchConfig(
        {
          auth_allowed_domains: domains.trim(),
          auth_session_days: Number(days) || 14,
        },
        adminKey || undefined,
      );
      setMessage("Configuración de acceso guardada");
      await load();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Error guardando acceso");
    } finally {
      setSavingAuthConfig(false);
    }
  }

  async function sendTestAlert() {
    setError(null);
    setMessage(null);
    try {
      const res = await adminApi.testAlert();
      setMessage(
        `Alerta de prueba enviada${res.slack ? " · Slack" : ""}${res.email ? " · email" : ""}`,
      );
    } catch (e) {
      setError(e instanceof Error ? e.message : "No se pudo enviar la alerta de prueba");
    }
  }

  async function handleGenerateApiKey() {
    setApiKeyBusy(true);
    setError(null);
    setMessage(null);
    try {
      const res = await adminApi.setApiKey({ generate: true }, adminKey || undefined);
      setApiKeyPlain(res.api_key);
      setApiKeyDraft("");
      setMessage(
        res.env_file_synced
          ? "API key generada y guardada. Recrea el contenedor web para que nginx use la nueva key."
          : "API key generada y guardada en DB. Copia/exporta ahora; recrea web cuando actualices .env.",
      );
      await load();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Error generando API key");
    } finally {
      setApiKeyBusy(false);
    }
  }

  async function handleSaveApiKey() {
    const value = apiKeyDraft.trim();
    if (value.length < 16) {
      setError("La API key debe tener al menos 16 caracteres");
      return;
    }
    setApiKeyBusy(true);
    setError(null);
    setMessage(null);
    try {
      const res = await adminApi.setApiKey({ api_key: value }, adminKey || undefined);
      setApiKeyPlain(res.api_key);
      setApiKeyDraft("");
      setMessage("API key guardada.");
      await load();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Error guardando API key");
    } finally {
      setApiKeyBusy(false);
    }
  }

  async function handleExportApiKey() {
    setApiKeyBusy(true);
    setError(null);
    try {
      const res = await adminApi.exportApiKey(adminKey || undefined);
      setApiKeyPlain(res.api_key);
      setMessage(`API key exportada (origen: ${res.source}).`);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Error exportando API key");
    } finally {
      setApiKeyBusy(false);
    }
  }

  async function copyApiKey() {
    if (!apiKeyPlain) return;
    try {
      await navigator.clipboard.writeText(apiKeyPlain);
      setApiKeyCopied(true);
      setTimeout(() => setApiKeyCopied(false), 2000);
    } catch {
      setError("No se pudo copiar al portapapeles");
    }
  }

  function downloadApiKey() {
    if (!apiKeyPlain) return;
    const blob = new Blob([`${apiKeyPlain}\n`], { type: "text/plain;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = "aeo-api-key.txt";
    a.click();
    URL.revokeObjectURL(url);
  }

  const separateAdmin = config?.admin_key_mode === "separate";

  const systemWarnings = useMemo((): StructuredWarning[] => {
    const out: StructuredWarning[] = [];
    if (status && !status.backup.configured) {
      out.push({
        id: "backup-s3",
        severity: "warning",
        title: "Backup S3/R2 no configurado",
        explanation: "No hay bucket S3/R2 para copias de seguridad automáticas.",
        impact: "Una pérdida del volumen de datos no tendría restauración off-site.",
        action: "Configura S3_BUCKET y S3_ACCESS_KEY (ver docs/DEPLOY_VPS.md).",
      });
    }
    if (config?.admin_key_mode === "shared") {
      out.push({
        id: "admin-shared",
        severity: "critical",
        title: "Modo admin shared",
        explanation: "Cualquiera con la API key puede cambiar budgets y credenciales.",
        impact: "Riesgo de cambios de configuración no autorizados en producción.",
        action: "Define AEO_ADMIN_KEY para separar lecturas y escrituras admin.",
      });
    }
    if (status?.alerts && !status.alerts.configured) {
      out.push({
        id: "alerts-empty",
        severity: "warning",
        title: "Alertas sin destinatario",
        explanation: "No hay webhook de Slack ni SMTP con destinatario.",
        impact: "Un cierre en error, parcial o por encima del umbral de eventos no avisa a nadie.",
        action: "Configura Slack o el correo en esta pantalla cuando tengas el canal.",
      });
    }
    const pq = status?.pending_queues as
      | {
          llm_measured?: number;
          llm_eligible?: number;
          llm_catalog?: number;
          llm_coverage_ok?: boolean;
          llm_measured_week?: string | null;
          llm_ratio_label?: string | null;
          llm_denominator_note?: string | null;
        }
      | undefined;
    if (
      pq &&
      typeof pq.llm_measured === "number" &&
      typeof pq.llm_eligible === "number" &&
      pq.llm_eligible > 0 &&
      pq.llm_measured < pq.llm_eligible
    ) {
      out.push({
        id: "llm-coverage-gap",
        severity: "critical",
        title: `LLM medidos ${pq.llm_ratio_label ?? `${pq.llm_measured}/${pq.llm_eligible}`}`,
        explanation: pq.llm_measured_week
          ? `La semana ${pq.llm_measured_week} midió menos prompts LLM que los elegibles (chat|both). Catálogo activo diagnóstico: ${pq.llm_catalog ?? "—"}.`
          : "La última semana cerrada midió menos prompts LLM que los elegibles (chat|both).",
        impact: "La cobertura semanal está incompleta; no comparar KPIs como si fuera el set completo.",
        action:
          "Denominador canónico = elegibles, no el catálogo (serp incluido). Revisa prompts chat|both activos.",
      });
    }
    const last = status?.executions.last_run;
    if (last?.status === "partial" || last?.status === "error") {
      out.push({
        id: "last-run-bad",
        severity: last.status === "error" ? "critical" : "warning",
        title: `Última corrida: ${STATUS_LABEL[last.status] ?? last.status}`,
        explanation: `La corrida ${last.run_id} terminó en estado ${last.status}.`,
        impact:
          last.status === "partial"
            ? "KPIs pueden basarse en cobertura incompleta si usas «última disponible»."
            : "No hay una corrida completa reciente; revisa errores antes de decidir.",
        action:
          last.status === "partial"
            ? "Revisa cobertura en Ejecuciones y reintenta faltantes si procede."
            : "Revisa logs / Estado del sistema y relanza cuando el proveedor esté OK.",
      });
    }
    return out;
  }, [status, config]);

  return (
    <ErrorBoundary title="Error en Sistema">
    <div style={styles.wrap}>
      <SectionTabs
        label="Secciones de Sistema"
        value={tab}
        tabs={[
          { id: "ops", label: "Operaciones" },
          { id: "api", label: "API y MCP" },
        ]}
        onChange={setTab}
      />

      {tab === "api" ? (
        <ApiMcpDocsTab />
      ) : loading ? (
        <section style={styles.card}>
          <p style={styles.help}>Cargando estado del sistema…</p>
        </section>
      ) : (
        <>
      {error && <p style={styles.error}>{error}</p>}
      {message && <p style={styles.success}>{message}</p>}
      <WarningBanner warnings={systemWarnings} />

      {isAdmin && (
        <section style={styles.card}>
          <h2 style={styles.h2}>Configuración opcional</h2>
          <p style={styles.help}>
            Marca, mercado base, competidores iniciales y DataForSEO se completan en el
            onboarding. Aquí quedan presupuestos, alertas, usuarios y mercados extra.
          </p>
        </section>
      )}
      {isAdmin && <MarketsCard />}
      <UsersAdminPanel
        allowedDomains={authDomains}
        sessionDays={authSessionDays}
        onSaveAuthConfig={handleSaveAuthConfig}
        savingAuthConfig={savingAuthConfig}
      />

      <section style={styles.card}>
        <h2 style={styles.h2}>Estado del sistema</h2>
        <div style={styles.grid}>
          <StatusCard
            title="Base de datos"
            ok={status?.system.db_status === "connected"}
            lines={[
              `Backend: ${status?.system.db_backend ?? "—"}`,
              `Clusters: ${status?.prompts.clusters ?? 0}`,
            ]}
          />
          <StatusCard
            title="Prompts"
            ok={(status?.prompts.active ?? 0) > 0}
            lines={[
              `${status?.prompts.active ?? 0} activos`,
              `${status?.prompts.candidate ?? 0} candidatos · ${status?.prompts.archived ?? 0} archivados`,
              status?.pending_queues
                ? `Pendientes: LLM +${status.pending_queues.llm_expansion_to_add} · AIO async ${status.pending_queues.aio_async_pending}`
                : "Pendientes: —",
            ]}
          />
          <StatusCard
            title="DataForSEO"
            ok={Boolean(status?.dataforseo.auth_ok)}
            lines={[
              status?.dataforseo.configured ? `Email: ${status.dataforseo.login_masked}` : "Sin configurar",
              status?.dataforseo.balance_usd != null
                ? `Saldo: $${status.dataforseo.balance_usd.toFixed(2)}`
                : "Saldo: —",
            ]}
          />
          <StatusCard
            title="Ejecuciones"
            ok={!status?.executions.running}
            lines={[
              status?.executions.running
                ? `En curso: ${status.executions.running.run_id}`
                : `Última: ${status?.executions.last_run?.run_id ?? "—"}`,
              status?.executions.last_run?.status
                ? `Estado: ${STATUS_LABEL[status.executions.last_run.status] ?? status.executions.last_run.status}`
                : "Sin corridas",
            ]}
          />
        </div>
      </section>

      <section style={styles.card}>
        <h2 style={styles.h2}>Costes del mes</h2>
        <div style={styles.costRow}>
          <Metric label="Gastado" value={`$${(status?.costs.monthly_spent_usd ?? 0).toFixed(2)}`} />
          <Metric label="Presupuesto" value={`$${(status?.costs.monthly_budget_usd ?? 0).toFixed(2)}`} />
          <Metric label="Restante" value={`$${(status?.costs.monthly_remaining_usd ?? 0).toFixed(2)}`} />
          <Metric label="Runs" value={String(status?.costs.runs_this_month.count ?? 0)} />
          <Metric
            label="Research"
            value={`$${(status?.costs.research_this_month.spent_usd ?? 0).toFixed(2)}`}
          />
        </div>
        <p style={styles.help}>
          SERP ({status?.costs.unit_costs.serp_method}): ${status?.costs.unit_costs.serp_usd.toFixed(4)}/call · LLM: $
          {status?.costs.unit_costs.llm_usd.toFixed(3)}/call
        </p>
        {status?.executions.recent?.length ? (
          <DataTable>
<table className="data-table">
            <thead>
              <tr>
                <th>Run</th>
                <th>Origen</th>
                <th>Modo</th>
                <th>Estado</th>
                <th>Coste est.</th>
              </tr>
            </thead>
            <tbody>
              {status.executions.recent.map((r) => (
                <tr key={r.run_id}>
                  <td>{r.run_id}</td>
                  <td>
                    {r.origin || "—"}
                    {r.actor ? ` · ${r.actor}` : ""}
                  </td>
                  <td>{r.mode}</td>
                  <td>{STATUS_LABEL[r.status ?? ""] ?? r.status}</td>
                  <td>${(r.cost_estimated_usd ?? 0).toFixed(2)}</td>
                </tr>
              ))}
            </tbody>
          </table>
</DataTable>
        ) : null}
      </section>

      {separateAdmin && (
        <section style={styles.card}>
          <h2 style={styles.h2}>Clave de administración</h2>
          <p style={styles.help}>
            Las operaciones de escritura requieren la clave admin (AEO_ADMIN_KEY). Se guarda solo en esta sesión del
            navegador.
          </p>
          <label style={styles.label}>
            X-Admin-Key
            <input
              type="password"
              style={styles.input}
              value={adminKey}
              onChange={(e) => persistAdminKey(e.target.value)}
              placeholder="Introduce AEO_ADMIN_KEY"
              autoComplete="off"
            />
          </label>
        </section>
      )}

      <section style={styles.card}>
        <h2 style={styles.h2}>Credenciales DataForSEO</h2>
        <p style={styles.help}>
          Usa el email y el API password de{" "}
          <a href="https://app.dataforseo.com/api-access" target="_blank" rel="noreferrer">
            API Access
          </a>
          . No uses la contraseña de la cuenta. Nunca se muestran en pantalla tras guardar.
        </p>
        {status?.dataforseo.configured && (
          <p style={styles.meta}>
            Actual: {status.dataforseo.login_masked} · origen {status.dataforseo.source}
            {status.dataforseo.auth_error ? ` · ${status.dataforseo.auth_error}` : ""}
          </p>
        )}
        <div style={styles.row}>
          <label style={styles.label}>
            Email
            <input
              style={styles.input}
              type="email"
              value={dfsLogin}
              onChange={(e) => setDfsLogin(e.target.value)}
              placeholder="tu@empresa.com"
              autoComplete="off"
            />
          </label>
          <label style={styles.label}>
            API password
            <input
              type="password"
              style={styles.input}
              value={dfsPassword}
              onChange={(e) => setDfsPassword(e.target.value)}
              placeholder="API password (no cuenta)"
              autoComplete="new-password"
            />
          </label>
        </div>
        <div style={styles.actions}>
          <button style={styles.secondaryBtn} disabled={testingDfs} onClick={() => void handleTestDfs(false)}>
            {testingDfs ? "Probando…" : "Probar credenciales actuales"}
          </button>
          <button
            style={styles.secondaryBtn}
            disabled={testingDfs || !dfsLogin || !dfsPassword}
            onClick={() => void handleTestDfs(true)}
          >
            Probar nuevas credenciales
          </button>
          <button
            style={styles.primaryBtn}
            disabled={savingCreds || !dfsLogin || !dfsPassword}
            onClick={() => void handleSaveCredentials()}
          >
            {savingCreds ? "Guardando…" : "Guardar credenciales"}
          </button>
        </div>
      </section>

      <section style={styles.card}>
        <h2 style={styles.h2}>Presupuestos y crons</h2>
        <div style={styles.row}>
          <label style={styles.label}>
            Presupuesto mensual (USD)
            <input style={styles.input} value={budgetMonthly} onChange={(e) => setBudgetMonthly(e.target.value)} />
          </label>
          <label style={styles.label}>
            Presupuesto semanal (EUR)
            <input style={styles.input} value={budgetWeekly} onChange={(e) => setBudgetWeekly(e.target.value)} />
          </label>
          <label style={styles.label}>
            Presupuesto diario SERP (EUR)
            <input style={styles.input} value={budgetDaily} onChange={(e) => setBudgetDaily(e.target.value)} />
          </label>
        </div>
        <div style={styles.row}>
          <label style={styles.label}>
            Cron semanal (SERP+LLM)
            <input style={styles.input} value={cronWeekly} onChange={(e) => setCronWeekly(e.target.value)} />
          </label>
          <label style={styles.label}>
            Cron mensual primario (último día)
            <input
              style={styles.input}
              value={cronMonthlyPrimary}
              onChange={(e) => setCronMonthlyPrimary(e.target.value)}
            />
          </label>
          <label style={styles.label}>
            Cron mensual fallback (día 1)
            <input
              style={styles.input}
              value={cronMonthlyFallback}
              onChange={(e) => setCronMonthlyFallback(e.target.value)}
            />
          </label>
        </div>
        <p style={styles.help}>
          Semanal: full SERP+LLM (default lunes 06:00 UTC). Mensual primario: días 28–31; el runner hace no-op si no es
          el último día del mes. Fallback día 1 cubre el mes anterior si faltó el primario. Los cambios de cron se
          aplican al guardar (recarga de supercronic).
        </p>
        <div style={styles.row}>
          <label style={styles.label}>
            Método SERP
            <select style={styles.input} value={serpMethod} onChange={(e) => setSerpMethod(e.target.value)}>
              <option value="standard">standard (~$0.0012/call)</option>
              <option value="live">live (~$0.004/call)</option>
            </select>
          </label>
          <label style={styles.label}>
            Modelo reformulación LLM
            <input style={styles.input} value={llmModel} onChange={(e) => setLlmModel(e.target.value)} />
          </label>
        </div>
        <div style={styles.actions}>
          <button style={styles.primaryBtn} disabled={savingConfig} onClick={() => void handleSaveConfig()}>
            {savingConfig ? "Guardando…" : "Guardar configuración"}
          </button>
          <button style={styles.secondaryBtn} onClick={() => void load()}>
            Recargar
          </button>
        </div>
      </section>

      <section style={styles.card}>
        <h2 style={styles.h2}>Targets Ejecutivo (vp_*)</h2>
        <p style={styles.help}>
          Mismos campos que enlaza Ejecutivo. Los valores los decide el operador; aquí solo
          lectura/edición admin. Fracciones 0–1 para SoV; ventana en semanas.
        </p>
        <div style={styles.row}>
          <label style={styles.label}>
            vp_sov_target
            <input style={styles.input} value={vpSovTarget} onChange={(e) => setVpSovTarget(e.target.value)} />
          </label>
          <label style={styles.label}>
            vp_sov_extra_mile
            <input
              style={styles.input}
              value={vpSovExtraMile}
              onChange={(e) => setVpSovExtraMile(e.target.value)}
            />
          </label>
          <label style={styles.label}>
            vp_window_weeks
            <input style={styles.input} value={vpWindowWeeks} onChange={(e) => setVpWindowWeeks(e.target.value)} />
          </label>
        </div>
        <div style={styles.actions}>
          <button style={styles.primaryBtn} disabled={savingConfig} onClick={() => void handleSaveConfig()}>
            {savingConfig ? "Guardando…" : "Guardar targets"}
          </button>
        </div>
      </section>

      <section style={styles.card}>
        <h2 style={styles.h2}>Alertas (Slack / email)</h2>
        <p style={styles.help}>
          Canal preparado sin credenciales reales: pega el webhook Slack o SMTP cuando el operador lo
          conecte. Se envían cuando una corrida termina en error, parcial o abortada por budget.
        </p>
        <div style={styles.row}>
          <label style={styles.label}>
            Slack webhook URL
            <input
              style={{ ...styles.input, minWidth: 320 }}
              type="password"
              value={slackWebhook}
              onChange={(e) => setSlackWebhook(e.target.value)}
              placeholder={
                config?.config?.slack_webhook_url?.configured
                  ? "Configurado (deja vacío para no cambiar)"
                  : "https://hooks.slack.com/…"
              }
              autoComplete="off"
            />
          </label>
          <label style={styles.label}>
            Email destino
            <input
              style={styles.input}
              value={alertEmailTo}
              onChange={(e) => setAlertEmailTo(e.target.value)}
              placeholder="equipo@theme.com"
            />
          </label>
          <label style={styles.label}>
            Email from
            <input
              style={styles.input}
              value={alertEmailFrom}
              onChange={(e) => setAlertEmailFrom(e.target.value)}
            />
          </label>
        </div>
        <div style={styles.row}>
          <label style={styles.label}>
            SMTP host
            <input style={styles.input} value={smtpHost} onChange={(e) => setSmtpHost(e.target.value)} />
          </label>
          <label style={styles.label}>
            SMTP port
            <input style={styles.input} value={smtpPort} onChange={(e) => setSmtpPort(e.target.value)} />
          </label>
          <label style={styles.label}>
            SMTP user
            <input style={styles.input} value={smtpUser} onChange={(e) => setSmtpUser(e.target.value)} />
          </label>
          <label style={styles.label}>
            SMTP password
            <input
              type="password"
              style={styles.input}
              value={smtpPassword}
              onChange={(e) => setSmtpPassword(e.target.value)}
              placeholder={
                config?.config?.smtp_password?.configured ? "Configurado (vacío = no cambiar)" : ""
              }
              autoComplete="new-password"
            />
          </label>
        </div>
        <div style={styles.row}>
          <label style={styles.label}>
            Caída SoV (pp / semana)
            <input style={styles.input} value={alertSovDrop} onChange={(e) => setAlertSovDrop(e.target.value)} />
          </label>
          <label style={styles.label}>
            Rival sube (pp)
            <input style={styles.input} value={alertRivalRise} onChange={(e) => setAlertRivalRise(e.target.value)} />
          </label>
          <label style={styles.label}>
            Cobertura mínima (0-1)
            <input style={styles.input} value={alertCoverageMin} onChange={(e) => setAlertCoverageMin(e.target.value)} />
          </label>
          <label style={styles.label}>
            Errores DataForSEO
            <input style={styles.input} value={alertDfsErrors} onChange={(e) => setAlertDfsErrors(e.target.value)} />
          </label>
          <label style={styles.label}>
            Presupuesto (%)
            <input style={styles.input} value={alertBudgetPct} onChange={(e) => setAlertBudgetPct(e.target.value)} />
          </label>
        </div>
        <div style={styles.actions}>
          <button style={styles.primaryBtn} disabled={savingConfig} onClick={() => void handleSaveConfig()}>
            {savingConfig ? "Guardando…" : "Guardar alertas"}
          </button>
        </div>
      </section>

      <section style={styles.card}>
        <h2 style={styles.h2}>Dominios excluidos en gaps</h2>
        <p style={styles.help}>
          Estos dominios no se usan como rival en gaps ni en generación de oportunidades (unión con la
          denylist global: YouTube, Wikipedia, etc.). Afecta análisis futuros, no reescribe históricos.
        </p>
        <div style={styles.row}>
          <label style={{ ...styles.label, flex: 1, minWidth: 240 }}>
            Añadir dominio
            <input
              style={styles.input}
              value={gapExcludeDraft}
              onChange={(e) => setGapExcludeDraft(e.target.value)}
              placeholder="ej. medium.com"
              onKeyDown={(e) => {
                if (e.key === "Enter") {
                  e.preventDefault();
                  void (async () => {
                    const d = gapExcludeDraft.trim();
                    if (!d) return;
                    setSavingGapExclude(true);
                    setError(null);
                    try {
                      const res = await api.addGapExcludedDomain(d);
                      setGapExcluded(res.from_config);
                      setGapExcludeDraft("");
                      setMessage(`Excluido: ${res.domain}`);
                    } catch (err) {
                      setError(err instanceof Error ? err.message : "Error añadiendo dominio");
                    } finally {
                      setSavingGapExclude(false);
                    }
                  })();
                }
              }}
            />
          </label>
          <button
            style={styles.primaryBtn}
            disabled={savingGapExclude || !gapExcludeDraft.trim()}
            onClick={() =>
              void (async () => {
                const d = gapExcludeDraft.trim();
                if (!d) return;
                setSavingGapExclude(true);
                setError(null);
                try {
                  const res = await api.addGapExcludedDomain(d);
                  setGapExcluded(res.from_config);
                  setGapExcludeDraft("");
                  setMessage(`Excluido: ${res.domain}`);
                } catch (err) {
                  setError(err instanceof Error ? err.message : "Error añadiendo dominio");
                } finally {
                  setSavingGapExclude(false);
                }
              })()
            }
          >
            Añadir
          </button>
        </div>
        {gapExcluded.length > 0 ? (
          <ul style={styles.list}>
            {gapExcluded.map((d) => (
              <li key={d} style={{ display: "flex", gap: 8, alignItems: "center", flexWrap: "wrap" }}>
                <code>{d}</code>
                <button
                  type="button"
                  style={styles.secondaryBtn}
                  disabled={savingGapExclude}
                  onClick={() =>
                    void (async () => {
                      setSavingGapExclude(true);
                      try {
                        const res = await api.removeGapExcludedDomain(d);
                        setGapExcluded(res.from_config);
                        setMessage(`Quitado de exclusión: ${d}`);
                      } catch (err) {
                        setError(err instanceof Error ? err.message : "Error quitando dominio");
                      } finally {
                        setSavingGapExclude(false);
                      }
                    })()
                  }
                >
                  Quitar
                </button>
              </li>
            ))}
          </ul>
        ) : (
          <p style={styles.help}>Sin dominios extra en config (solo denylist de archivo).</p>
        )}
        {gapDenylist.length > 0 && (
          <p style={{ ...styles.help, marginTop: 8 }}>
            Denylist fija ({gapDenylist.length}): {gapDenylist.slice(0, 8).join(", ")}
            {gapDenylist.length > 8 ? "…" : ""}
          </p>
        )}
      </section>

      <section style={styles.card}>
        <h2 style={styles.h2}>Seguridad y backup</h2>
        <ul style={styles.list}>
          <li>API key configurada: {status?.system.api_key_set ? "sí" : "no (dev)"}</li>
          <li>
            API key: {status?.system.api_key?.masked || "—"} · origen{" "}
            {status?.system.api_key?.source ?? "—"}
            {status?.system.api_key?.env_still_active ? " · nginx aún usa key antigua de env" : ""}
          </li>
          <li>Modo admin: {config?.admin_key_mode ?? "—"}</li>
          <li>Backup S3/R2: {status?.backup.configured ? "configurado" : "no configurado"}</li>
          <li>Cron backup: {status?.backup.cron ?? "—"}</li>
          <li>Último backup: {status?.backup.last_success ?? "sin copia registrada"}</li>
          <li>Último restore OK: {status?.backup.last_restore_ok ?? "sin prueba registrada"}</li>
          {status?.backup.last_error ? <li>Error backup: {status.backup.last_error}</li> : null}
          <li>
            Semana completa: {status?.monitoring?.latest_complete_week ?? "—"}
            {status?.monitoring?.coverage != null
              ? ` · cobertura D2-A del run ${(status.monitoring.coverage * 100).toFixed(1)}%`
              : ""}
            {status?.monitoring?.huecos != null ? ` · huecos ${status.monitoring.huecos}` : ""}
            {status?.monitoring?.error_events != null
              ? ` · ${status.monitoring.error_events} eventos de error`
              : ""}
            {status?.monitoring?.threshold != null ? ` · umbral ${status.monitoring.threshold}` : ""}
            {status?.monitoring?.status ? ` · estado ${status.monitoring.status}` : ""}
          </li>
          {status?.monitoring?.status === "alert" ? (
            <li>
              Alerta: los eventos de error superan el umbral.
              {status.monitoring.reason ? ` ${status.monitoring.reason}` : ""}
            </li>
          ) : null}
          <li>
            Canal de alertas:{" "}
            {status?.alerts?.configured
              ? [status.alerts.slack ? "Slack" : null, status.alerts.email ? "email" : null]
                  .filter(Boolean)
                  .join(" + ")
              : "ninguno"}
            <button
              type="button"
              style={{ ...styles.help, marginLeft: 8 }}
              onClick={() => void sendTestAlert()}
            >
              Enviar alerta de prueba
            </button>
          </li>
        </ul>
        <DomainRolesEditor />
        <LlmExpansionBox />
        <GeoAuditSummary />
        {isAdmin ? (
          <div style={{ marginTop: 12 }}>
            <h3 style={{ ...styles.h2, fontSize: 15 }}>AEO_API_KEY</h3>
            <p style={styles.help}>
              Key para REST externo y MCP (<code>Authorization: Bearer …</code>). Solo admins. Tras
              generar/guardar, cópiala aquí o en <strong>API y MCP</strong> (ahí también se exporta
              el JSON de Cursor con la clave). Recrea <code>web</code> si quieres que nginx inyecte
              la nueva.
            </p>
            <label style={styles.label}>
              Pegar key existente (opcional)
              <input
                type="password"
                style={styles.input}
                value={apiKeyDraft}
                onChange={(e) => setApiKeyDraft(e.target.value)}
                placeholder="mín. 16 caracteres"
                autoComplete="off"
              />
            </label>
            <div style={styles.actions}>
              <button
                type="button"
                style={styles.primaryBtn}
                disabled={apiKeyBusy}
                onClick={() => void handleGenerateApiKey()}
              >
                {apiKeyBusy ? "…" : "Generar y guardar"}
              </button>
              <button
                type="button"
                style={styles.secondaryBtn}
                disabled={apiKeyBusy || apiKeyDraft.trim().length < 16}
                onClick={() => void handleSaveApiKey()}
              >
                Guardar key pegada
              </button>
              <button
                type="button"
                style={styles.secondaryBtn}
                disabled={apiKeyBusy || !status?.system.api_key_set}
                onClick={() => void handleExportApiKey()}
              >
                Exportar / revelar
              </button>
            </div>
            {apiKeyPlain ? (
              <div style={{ marginTop: 12 }}>
                <pre style={styles.preKey}>{apiKeyPlain}</pre>
                <div style={styles.actions}>
                  <button type="button" style={styles.secondaryBtn} onClick={() => void copyApiKey()}>
                    {apiKeyCopied ? "Copiada" : "Copiar"}
                  </button>
                  <button type="button" style={styles.secondaryBtn} onClick={downloadApiKey}>
                    Descargar .txt
                  </button>
                  <button
                    type="button"
                    style={styles.secondaryBtn}
                    onClick={() => setApiKeyPlain(null)}
                  >
                    Ocultar
                  </button>
                </div>
              </div>
            ) : null}
          </div>
        ) : (
          <p style={styles.help}>Solo un admin puede generar o exportar la API key.</p>
        )}
        <button style={styles.secondaryBtn} onClick={() => void api.health().then(() => setMessage("Health check OK"))}>
          Probar /health
        </button>
      </section>
        </>
      )}
    </div>
    </ErrorBoundary>
  );
}

function StatusCard({ title, ok, lines }: { title: string; ok: boolean; lines: string[] }) {
  return (
    <div style={{ ...styles.statusCard, borderColor: ok ? "#a5d6a7" : "#ffcc80" }}>
      <div style={styles.statusTitle}>
        <span style={{ ...styles.dot, background: ok ? "#2e7d32" : "#ef6c00" }} />
        {title}
      </div>
      {lines.map((line) => (
        <div key={line} style={styles.statusLine}>
          {line}
        </div>
      ))}
    </div>
  );
}

function DomainRolesEditor() {
  const [items, setItems] = useState<{ pattern: string; role: string; note?: string | null }[]>([]);
  const [pattern, setPattern] = useState("");
  const [role, setRole] = useState("owned");
  const [note, setNote] = useState<string | null>(null);

  useEffect(() => {
    void fetch("/api/admin/domain-roles", { credentials: "include", headers: { "X-AEO-Origin": "ui" } })
      .then((res) => res.json())
      .then((body) => setItems(body.items ?? []))
      .catch(() => setItems([]));
  }, [note]);

  async function save() {
    setNote(null);
    const res = await fetch("/api/admin/domain-roles", {
      method: "POST",
      credentials: "include",
      headers: { "Content-Type": "application/json", "X-AEO-Origin": "ui" },
      body: JSON.stringify({ pattern, role }),
    });
    setNote(res.ok ? "Rol guardado" : `Error ${res.status}`);
    if (res.ok) setPattern("");
  }

  return (
    <div style={{ marginTop: 16 }}>
      <h3 style={{ fontSize: 15, margin: "0 0 8px" }}>Dominios owned / earned / competidor</h3>
      <ul style={styles.list}>
        {items.map((item) => (
          <li key={item.pattern}>
            {item.pattern} · {item.role}
          </li>
        ))}
      </ul>
      <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
        <input value={pattern} onChange={(e) => setPattern(e.target.value)} placeholder="linkedin.com/company/…" style={styles.input} />
        <select value={role} onChange={(e) => setRole(e.target.value)} style={styles.input}>
          <option value="owned">owned</option>
          <option value="earned">earned</option>
          <option value="competitor">competidor</option>
        </select>
        <button type="button" onClick={() => void save()}>
          Guardar
        </button>
      </div>
      {note ? <p style={styles.help}>{note}</p> : null}
    </div>
  );
}

function GeoAuditSummary() {
  const [summary, setSummary] = useState<{
    urls: number;
    audited_at?: string | null;
    high: number;
    medium: number;
    low: number;
  } | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    void api
      .geoAudits({ limit: 1 })
      .then((res) => {
        if (res.summary) {
          setSummary(res.summary);
          return;
        }
        const items = res.items ?? [];
        const stamps = items
          .map((item) => (typeof item.audited_at === "string" ? item.audited_at : ""))
          .filter(Boolean)
          .sort();
        const latest = stamps.length ? stamps[stamps.length - 1] : "";
        setSummary({
          urls: res.count ?? items.length,
          audited_at: latest || null,
          high: items.filter((item) => item.priority === "high").length,
          medium: items.filter((item) => item.priority === "medium").length,
          low: items.filter((item) => item.priority === "low").length,
        });
      })
      .catch((e: unknown) => setError(e instanceof Error ? e.message : "Sin auditoría GEO"));
  }, []);

  const when = summary?.audited_at
    ? new Date(summary.audited_at).toLocaleString("es-ES", { timeZone: "Europe/Madrid" })
    : "sin auditoría registrada";

  return (
    <div style={{ marginTop: 16 }}>
      <h3 style={{ fontSize: 15, margin: "0 0 8px" }}>Auditoría GEO</h3>
      {error ? <p style={styles.help}>{error}</p> : null}
      <p style={{ ...styles.help, marginBottom: 8 }}>
        Última auditoría: {when}. URLs: {summary?.urls ?? "—"}. Alta {summary?.high ?? 0} · media{" "}
        {summary?.medium ?? 0} · baja {summary?.low ?? 0}.
      </p>
      <p style={styles.help}>
        Revisión HTTP de robots, llms.txt y schema sobre URLs propias citadas. No consume
        DataForSEO ni LLM. El detalle y el relanzamiento están en Citas.
      </p>
    </div>
  );
}

function LlmExpansionBox() {
  const [preview, setPreview] = useState<string | null>(null);
  const [autoInfo, setAutoInfo] = useState<{
    eligible_now: number;
    target: number;
    at_target: boolean;
    monthly_cost_usd: number;
    measured?: number | null;
    eligible?: number | null;
    catalog?: number | null;
    measured_week?: string | null;
    measured_run_id?: string | null;
  } | null>(null);

  useEffect(() => {
    void Promise.all([
      api.llmExpansionPreview(150),
      adminApi.status().catch(() => null),
    ]).then(([r, status]) => {
      const pq = status?.pending_queues as
        | {
            llm_measured?: number;
            llm_eligible?: number;
            llm_catalog?: number;
            llm_measured_week?: string;
            llm_measured_run_id?: string;
          }
        | undefined;
      const measured =
        pq && typeof pq.llm_measured === "number"
          ? pq.llm_measured
          : status?.executions?.last_run?.n_llm_planned != null
            ? Math.round(Number(status.executions.last_run.n_llm_planned) / 3)
            : null;
      setAutoInfo({
        eligible_now: r.eligible_now,
        target: r.target,
        at_target: r.at_target,
        monthly_cost_usd: r.monthly_cost_usd,
        measured: Number.isFinite(measured as number) ? (measured as number) : null,
        eligible: pq?.llm_eligible ?? null,
        catalog: pq?.llm_catalog ?? null,
        measured_week: pq?.llm_measured_week ?? null,
        measured_run_id: pq?.llm_measured_run_id ?? null,
      });
    }).catch(() => null);
  }, []);

  async function run(confirm: boolean) {
    const res = await fetch("/api/admin/llm-expansion", {
      method: "POST",
      credentials: "include",
      headers: { "Content-Type": "application/json", "X-AEO-Origin": "ui" },
      body: JSON.stringify({ target: 150, confirm }),
    });
    const body = await res.json().catch(() => ({}));
    if (!res.ok) {
      setPreview(typeof body.detail === "string" ? body.detail : `Error ${res.status}`);
      return;
    }
    const atTarget = body.at_target
      ? ` Cobertura no-brand en objetivo (${body.eligible_now}/${body.target}). No hay prompts serp que añadir.`
      : "";
    setPreview(
      `Elegibles ${body.eligible_now} → ${body.eligible_after ?? body.eligible_now}. Añadir ${body.to_add}. Coste mensual est. $${body.monthly_cost_usd} (tope $${body.monthly_budget_usd}). ${body.status}.${atTarget}`,
    );
    // Refresh auto info after applying
    void api.llmExpansionPreview(150).then((r) =>
      setAutoInfo((prev) => ({
        eligible_now: r.eligible_now,
        target: r.target,
        at_target: r.at_target,
        monthly_cost_usd: r.monthly_cost_usd,
        measured: prev?.measured ?? null,
        eligible: prev?.eligible ?? null,
        catalog: prev?.catalog ?? null,
        measured_week: prev?.measured_week ?? null,
        measured_run_id: prev?.measured_run_id ?? null,
      })),
    );
  }

  return (
    <div style={{ marginTop: 16 }}>
      <h3 style={{ fontSize: 15, margin: "0 0 8px" }}>Cobertura LLM (no-brand)</h3>
      {autoInfo && (
        <p style={{ ...styles.help, marginBottom: 8, fontWeight: 600 }}>
          Medidos ({autoInfo.measured_week ?? "semana cerrada"}
          {autoInfo.measured_run_id ? ` · ${autoInfo.measured_run_id}` : ""}):{" "}
          {autoInfo.measured ?? "—"}
          {" / "}
          {autoInfo.eligible ?? "—"} elegibles
          {" · "}
          catálogo {autoInfo.catalog ?? "—"} (diagnóstico)
          {" · "}
          Expansión no-brand: {autoInfo.eligible_now} / {autoInfo.target}
          {autoInfo.at_target
            ? " ✓ objetivo alcanzado"
            : ` · coste est. $${autoInfo.monthly_cost_usd}/mes si se sube al objetivo`}
          {autoInfo.eligible != null &&
          autoInfo.measured != null &&
          autoInfo.measured < autoInfo.eligible
            ? " ⚠ cobertura incompleta"
            : ""}
        </p>
      )}
      <p style={styles.help}>
        Denominador LLM = elegibles (chat|both, incl. brand). Medidos = prompts distintos con
        respuesta LLM en la última semana cerrada. El catálogo activo (incl. serp) es diagnóstico
        y no es el denominador. Expansión no-brand excluye cluster brand (objetivo 150).
      </p>
      <button type="button" onClick={() => void run(false)}>
        Estimar coste
      </button>
      <button type="button" style={{ marginLeft: 8 }} onClick={() => void run(true)}>
        Aplicar si cabe en el presupuesto
      </button>
      {preview ? <p style={styles.help}>{preview}</p> : null}
    </div>
  );
}

function Metric({ label, value }: { label: string; value: string }) {
  return (
    <div style={styles.metric}>
      <div style={styles.metricLabel}>{label}</div>
      <div style={styles.metricValue}>{value}</div>
    </div>
  );
}

const styles: Record<string, React.CSSProperties> = {
  wrap: { display: "grid", gap: 20 },
  tablist: {
    display: "inline-flex",
    gap: 4,
    padding: 4,
    borderRadius: 10,
    background: theme.gray100,
    border: `1px solid ${theme.gray300}`,
    width: "fit-content",
  },
  tabActive: {
    background: theme.white,
    color: theme.green400,
    border: `1px solid ${theme.gray300}`,
    borderRadius: 8,
    padding: "8px 14px",
    fontWeight: 700,
    cursor: "pointer",
  },
  tabIdle: {
    background: "transparent",
    color: "#445",
    border: "1px solid transparent",
    borderRadius: 8,
    padding: "8px 14px",
    cursor: "pointer",
    fontWeight: 600,
  },
  card: {
    background: theme.white,
    border: `1px solid ${theme.gray300}`,
    borderRadius: 12,
    padding: 16,
  },
  h2: { marginTop: 0, color: theme.green400, fontSize: 18 },
  help: { color: "#556", fontSize: 13, margin: "4px 0 12px" },
  meta: { fontSize: 12, color: "#445", marginBottom: 12 },
  grid: {
    display: "grid",
    gridTemplateColumns: "repeat(auto-fit, minmax(220px, 1fr))",
    gap: 12,
  },
  statusCard: {
    border: "1px solid",
    borderRadius: 10,
    padding: 12,
    background: theme.gray100,
  },
  statusTitle: { fontWeight: 700, marginBottom: 8, display: "flex", alignItems: "center", gap: 8 },
  dot: { width: 10, height: 10, borderRadius: "50%", display: "inline-block" },
  statusLine: { fontSize: 13, lineHeight: 1.5, opacity: 0.85 },
  costRow: { display: "flex", gap: 16, flexWrap: "wrap", marginBottom: 8 },
  metric: { minWidth: 100 },
  metricLabel: { fontSize: 11, textTransform: "uppercase", opacity: 0.65, letterSpacing: 0.4 },
  metricValue: { fontSize: 22, fontWeight: 700, color: theme.green400 },
  row: { display: "flex", gap: 16, flexWrap: "wrap", alignItems: "flex-end", marginBottom: 12 },
  label: { display: "flex", flexDirection: "column", gap: 4, fontSize: 12, color: "#445", minWidth: 180 },
  input: { padding: "8px 10px", borderRadius: 8, border: `1px solid ${theme.gray300}`, fontSize: 14 },
  actions: { display: "flex", gap: 10, flexWrap: "wrap", marginTop: 8 },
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
    cursor: "pointer",
  },
  table: { width: "100%", borderCollapse: "collapse", fontSize: 13, marginTop: 12 },
  list: { margin: "0 0 12px", paddingLeft: 18, lineHeight: 1.7, fontSize: 14 },
  preKey: {
    margin: "8px 0 0",
    padding: 12,
    background: theme.gray100,
    borderRadius: 8,
    fontSize: 12,
    overflowX: "auto",
    wordBreak: "break-all",
    whiteSpace: "pre-wrap",
  },
  error: { color: "#b00020", margin: 0 },
  warnBox: {
    margin: "8px 0 12px",
    padding: "10px 12px",
    background: "#fff3cd",
    border: "1px solid #ffcc80",
    borderRadius: 8,
    fontSize: 13,
    lineHeight: 1.4,
  },
  success: { color: "#1b5e20", margin: 0 },
};
