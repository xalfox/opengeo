import type { CSSProperties } from "react";
import { theme } from "./theme";

export type WhatChangedAction = {
  message?: string;
  title?: string;
  detail?: string;
  prompt_id?: string;
  engine?: string;
};

export type WhatChangedInsight = {
  insight_id?: string;
  metric_key?: string;
  delta?: number | null;
  direction?: string | null;
  conclusion?: string;
  actionables?: WhatChangedAction[];
  confidence?: string | null;
  n_shared?: number | null;
};

export type PromptMover = {
  prompt_id?: string;
  text?: string;
  delta?: number | null;
};

export type WhatChangedPayload = {
  available?: boolean;
  confidence?: string | null;
  n_shared?: number | null;
  compare?: { period_a?: string | null; period_b?: string | null } | null;
  insights?: WhatChangedInsight[];
};

const METRIC_LABELS: Record<string, string> = {
  brand_visibility_rate: "Visibilidad de marca",
  mention_share_of_voice: "SoV de menciones",
  share_of_voice: "SoV de citas",
  serp_citation_rate: "Cita en AIO",
  classic_sov: "SoV clásico SERP",
  llm_mention_rate: "Menciones LLM",
  gap_vs_rival_pp: "Gap vs rival",
};

function fmtPp(delta: number | null | undefined): string {
  if (typeof delta !== "number" || Number.isNaN(delta)) return "—";
  const v = delta * 100;
  return `${v >= 0 ? "+" : ""}${v.toFixed(2)} pp`;
}

function shortPrompt(text: string | undefined, id: string | undefined): string {
  const raw = (text || "").trim() || id || "prompt";
  return raw.length > 72 ? `${raw.slice(0, 71)}…` : raw;
}

function highlightedGap(items: WhatChangedInsight[]): string | null {
  for (const ins of items) {
    const match = String(ins.conclusion || "").match(/Gap destacado: ([^.]+)\./);
    if (match?.[1]) return match[1].trim();
  }
  return null;
}

const badgeStyle = (kind: "tracked" | "weak" | "ok"): CSSProperties => ({
  display: "inline-block",
  marginLeft: 8,
  padding: "1px 7px",
  borderRadius: 9,
  fontSize: 11,
  fontWeight: 600,
  color: kind === "tracked" ? theme.green400 : "#181B1A",
  background: kind === "tracked" ? theme.lime300 : "rgba(24,27,26,0.12)",
});

export function RivalStatusBadge({ status }: { status?: string | null }) {
  if (!status) return null;
  const tracked = status === "tracked";
  return (
    <span style={badgeStyle("tracked")} data-status={status}>
      {tracked ? "tracked" : "descubierto"}
    </span>
  );
}

export function WhatChangedCard({
  what,
  movers,
}: {
  what?: WhatChangedPayload | null;
  movers?: { gains?: PromptMover[]; drops?: PromptMover[] } | null;
}) {
  if (!what || !what.available) return null;
  const conf = what.confidence || "";
  const confLabel =
    conf === "comparable" ? "comparable" : conf === "weak" ? "confianza débil" : "no comparable";
  const items = [...(what.insights ?? [])].sort(
    (a, b) => Math.abs(b.delta ?? 0) - Math.abs(a.delta ?? 0),
  );
  const gap = highlightedGap(items);
  const seen = new Set<string>();
  const actions: { title: string; detail?: string }[] = [];
  for (const ins of items) {
    for (const action of ins.actionables ?? []) {
      const title = (action.title || action.message || "").trim();
      if (!title || seen.has(title)) continue;
      seen.add(title);
      actions.push({ title, detail: action.detail });
      if (actions.length >= 3) break;
    }
    if (actions.length >= 3) break;
  }
  const gains = (movers?.gains ?? []).filter((m) => typeof m.delta === "number").slice(0, 3);
  const drops = (movers?.drops ?? []).filter((m) => typeof m.delta === "number").slice(0, 3);
  return (
    <section
      style={{
        border: "1px solid rgba(24,27,26,0.15)",
        borderRadius: 10,
        padding: "12px 14px",
        marginTop: 12,
        background: "rgba(255,255,255,0.6)",
        display: "grid",
        gap: 10,
      }}
    >
      <h3 style={{ margin: 0, fontSize: 15 }}>
        Qué cambió
        <span style={{ fontWeight: 400, fontSize: 12, opacity: 0.75 }}>
          {what.compare?.period_a ? ` · ${what.compare.period_a} → ${what.compare.period_b}` : ""}
          {typeof what.n_shared === "number" ? ` · n compartido ${what.n_shared}` : ""}
        </span>
        <span style={badgeStyle(conf === "comparable" ? "ok" : "weak")}>{confLabel}</span>
      </h3>
      {items.length === 0 && <p style={{ opacity: 0.6, margin: 0 }}>Sin cambios destacados</p>}
      {items.length > 0 && (
        <ul style={{ margin: 0, padding: 0, listStyle: "none", display: "grid", gap: 6 }}>
          {items.map((ins, i) => {
            const negative = (ins.delta ?? 0) < 0;
            return (
              <li
                key={ins.insight_id ?? i}
                style={{
                  display: "flex",
                  justifyContent: "space-between",
                  gap: 12,
                  fontSize: 13,
                  padding: "6px 8px",
                  borderRadius: 8,
                  background: "rgba(24,27,26,0.04)",
                }}
              >
                <span>{METRIC_LABELS[ins.metric_key ?? ""] ?? ins.metric_key}</span>
                <span style={{ color: negative ? "#B3261E" : "#1B5E20", fontWeight: 600 }}>
                  {fmtPp(ins.delta)}
                </span>
              </li>
            );
          })}
        </ul>
      )}
      {(gains.length > 0 || drops.length > 0) && (
        <div style={{ display: "grid", gap: 4, fontSize: 12 }}>
          {gains.length > 0 && (
            <p style={{ margin: 0 }}>
              <strong>Suben: </strong>
              {gains
                .map((m) => `${shortPrompt(m.text, m.prompt_id)} (${fmtPp(m.delta)})`)
                .join(" · ")}
            </p>
          )}
          {drops.length > 0 && (
            <p style={{ margin: 0 }}>
              <strong>Caen: </strong>
              {drops
                .map((m) => `${shortPrompt(m.text, m.prompt_id)} (${fmtPp(m.delta)})`)
                .join(" · ")}
            </p>
          )}
        </div>
      )}
      {gap && (
        <p style={{ margin: 0, fontSize: 12, opacity: 0.8 }}>
          Hueco destacado: {gap}
        </p>
      )}
      {actions.length > 0 && (
        <ul style={{ margin: 0, paddingLeft: 18, fontSize: 12 }}>
          {actions.map((action) => (
            <li key={action.title}>
              {action.title}
              {action.detail ? <span style={{ opacity: 0.7 }}> — {action.detail}</span> : null}
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
