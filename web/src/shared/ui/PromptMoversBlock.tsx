import { useEffect, useState } from "react";
import { api, type PromptMovers } from "../api/api";
import { formatPromptLabel } from "../prompts";
import { theme } from "../theme";
import { DataTable } from "./DataTable";

type Props = {
  allowPartial?: boolean;
  enabled?: boolean;
  limit?: number;
};

function pct(row: {
  delta: number | null;
  change_label?: string | null;
  previous_presence_rate?: number | null;
}) {
  // Only trust backend "nuevo" when the prompt was absent previously.
  if (row.change_label === "nuevo" && (row.previous_presence_rate ?? 0) <= 0) {
    return "nuevo";
  }
  if (row.change_label === "sin datos" && (row.previous_presence_rate ?? 0) > 0) {
    return "sin datos";
  }
  if (typeof row.delta !== "number") {
    if (row.change_label === "nuevo" || row.change_label === "sin datos") return row.change_label;
    return "—";
  }
  // Shared prompts with a large swing are still LFL pp — never relabel as "nuevo".
  const v = row.delta * 100;
  const sign = v > 0 ? "+" : "";
  return `${sign}${v.toFixed(1)} pp`;
}

export function PromptMoversBlock({
  allowPartial = false,
  enabled = true,
  limit = 5,
}: Props) {
  const [data, setData] = useState<PromptMovers | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!enabled) {
      setData(null);
      return;
    }
    let cancelled = false;
    (async () => {
      try {
        const w = await api.promptMovers(allowPartial, limit);
        if (!cancelled) setData(w);
      } catch (e) {
        if (!cancelled) setError(e instanceof Error ? e.message : "Error");
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [allowPartial, enabled, limit]);

  if (!enabled) return null;
  if (error) return null;
  if (!data?.available) {
    return (
      <section style={styles.wrap}>
        <h3 style={styles.h3}>Prompts con mayores cambios</h3>
        <p style={styles.muted}>Sin corrida anterior comparable todavía.</p>
      </section>
    );
  }

  return (
    <section style={styles.wrap}>
      <h3 style={styles.h3}>Prompts con mayores cambios</h3>
      <p style={styles.meta}>
        {data.previous_serp_run_id || data.previous_llm_run_id || "—"} →{" "}
        {data.current_serp_run_id || data.current_llm_run_id || "—"}
        {data.shared_prompts != null ? ` · ${data.shared_prompts} prompts compartidos` : ""}
      </p>
      <div style={styles.columns}>
        <div>
          <h4 style={styles.h4}>Mayores logros</h4>
          <DataTable>
<table className="data-table">
            <thead>
              <tr>
                <th style={styles.th}>Cambiar</th>
                <th style={styles.th}>Prompt</th>
              </tr>
            </thead>
            <tbody>
              {data.gains.length === 0 && (
                <tr>
                  <td colSpan={2} style={styles.mutedCell}>
                    Sin ganancias
                  </td>
                </tr>
              )}
              {data.gains.map((g) => (
                <tr key={`g-${g.prompt_id}`}>
                  <td style={{ ...styles.td, color: theme.green400 }}>{pct(g)}</td>
                  <td style={styles.td} title={g.prompt_id}>
                    {formatPromptLabel(g)}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
</DataTable>
        </div>
        <div>
          <h4 style={styles.h4}>Mayores caídas</h4>
          <DataTable>
<table className="data-table">
            <thead>
              <tr>
                <th style={styles.th}>Cambiar</th>
                <th style={styles.th}>Prompt</th>
              </tr>
            </thead>
            <tbody>
              {data.drops.length === 0 && (
                <tr>
                  <td colSpan={2} style={styles.mutedCell}>
                    Sin caídas
                  </td>
                </tr>
              )}
              {data.drops.map((d) => (
                <tr key={`d-${d.prompt_id}`}>
                  <td style={{ ...styles.td, color: "#b00020" }}>{pct(d)}</td>
                  <td style={styles.td} title={d.prompt_id}>
                    {formatPromptLabel(d)}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
</DataTable>
        </div>
      </div>
    </section>
  );
}

const styles: Record<string, React.CSSProperties> = {
  wrap: {
    background: theme.white,
    border: `1px solid ${theme.gray300}`,
    borderRadius: 12,
    padding: 16,
    display: "grid",
    gap: 10,
  },
  h3: { margin: 0, fontSize: 15, color: theme.green400 },
  h4: { margin: "0 0 6px", fontSize: 13, color: theme.black },
  meta: { margin: 0, fontSize: 12, opacity: 0.7 },
  muted: { margin: 0, fontSize: 12, opacity: 0.6 },
  mutedCell: { fontSize: 12, opacity: 0.6, padding: "8px 6px" },
  columns: {
    display: "grid",
    gridTemplateColumns: "repeat(auto-fit, minmax(260px, 1fr))",
    gap: 16,
  },
  table: { width: "100%", borderCollapse: "collapse" as const, fontSize: 13 },
  th: {
    textAlign: "left" as const,
    fontSize: 11,
    textTransform: "uppercase" as const,
    letterSpacing: "0.03em",
    opacity: 0.55,
    padding: "4px 6px",
    borderBottom: `1px solid ${theme.gray300}`,
  },
  td: {
    padding: "8px 6px",
    borderBottom: `1px solid ${theme.gray100}`,
    verticalAlign: "top" as const,
    fontWeight: 500,
  },
};
