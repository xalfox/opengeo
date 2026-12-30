import { useEffect, useState } from "react";
import { useParams } from "react-router-dom";
import { api } from "../../shared/api/api";
import { theme } from "../../shared/theme";

export function SharePage() {
  const { token } = useParams<{ token: string }>();
  const [payload, setPayload] = useState<Record<string, unknown> | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!token) return;
    api
      .resolveShare(token)
      .then((r) => setPayload(r))
      .catch((e) => setError(e instanceof Error ? e.message : "Enlace no válido"));
  }, [token]);

  const report = (payload?.report || {}) as Record<string, unknown>;
  const markdown = typeof report.markdown === "string" ? report.markdown : "";
  const period = typeof report.period === "string" ? report.period : "";

  return (
    <div style={styles.page}>
      <header style={styles.header}>
        <p style={styles.kicker}>OpenGEO · AEO</p>
        <h1 style={styles.h1}>Informe semanal (solo lectura)</h1>
        <p style={styles.sub}>
          Filtros bloqueados en el enlace compartido.
          {period ? ` Periodo: ${period}.` : ""}
        </p>
      </header>
      {error && <p style={styles.err}>{error}</p>}
      {!error && !payload && <p style={styles.sub}>Cargando…</p>}
      {markdown ? (
        <pre style={styles.pre}>{markdown}</pre>
      ) : payload && !error ? (
        <pre style={styles.pre}>{JSON.stringify(report, null, 2)}</pre>
      ) : null}
    </div>
  );
}

const styles: Record<string, React.CSSProperties> = {
  page: {
    maxWidth: 820,
    margin: "0 auto",
    padding: "32px 20px 64px",
    fontFamily: '"Inter", system-ui, sans-serif',
    background: `linear-gradient(180deg, ${theme.lime300}22, ${theme.white} 120px)`,
    minHeight: "100vh",
  },
  header: { marginBottom: 24 },
  kicker: { margin: 0, color: theme.green400, fontWeight: 600, letterSpacing: "0.04em" },
  h1: { margin: "8px 0 4px", fontSize: 28, color: theme.green400 },
  sub: { margin: 0, color: "#445", fontSize: 14 },
  err: { color: "#8a1f1f" },
  pre: {
    whiteSpace: "pre-wrap",
    background: theme.white,
    border: `1px solid ${theme.gray300}`,
    borderRadius: 12,
    padding: 20,
    fontSize: 13,
    lineHeight: 1.5,
  },
};
