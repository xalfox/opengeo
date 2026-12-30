import type { PromptDetail, SourceRef } from "../api/api";
import { UNCLUSTERED_ID } from "../clusters";

function formatSource(ref: SourceRef): string {
  const label = ref.title || ref.domain || ref.url || "fuente";
  if (ref.url) return `- [${label}](${ref.url})${ref.domain ? ` · ${ref.domain}` : ""}`;
  return `- ${label}${ref.domain ? ` · ${ref.domain}` : ""}`;
}

function listOrNone(items: string[], empty = "_Ninguno_"): string {
  if (items.length === 0) return empty;
  return items.map((d) => `- ${d}`).join("\n");
}

/** Build a Markdown document from a prompt detail payload. */
export function promptDetailToMarkdown(detail: PromptDetail): string {
  const { prompt, serp, llm, week, run_id } = detail;
  const lines: string[] = [];

  lines.push(`# ${prompt.text}`);
  lines.push("");
  lines.push(`- **id:** \`${prompt.prompt_id}\``);
  lines.push(`- **cluster:** ${prompt.cluster || UNCLUSTERED_ID}`);
  lines.push(`- **tipo:** ${prompt.type}`);
  lines.push(`- **run / semana:** ${run_id ? `run ${run_id}` : `semana ${week ?? "—"}`}`);
  lines.push("");

  const mentioned = llm.reduce((acc, r) => acc + (r.brand_mentioned ? 1 : 0), 0);
  const cited = llm.reduce((acc, r) => acc + (r.brand_cited ? 1 : 0), 0);
  const withSources = llm.reduce((acc, r) => acc + (r.sources?.length ? 1 : 0), 0);

  lines.push("## Resumen");
  lines.push("");
  if (serp) {
    lines.push("### Google AIO (SERP)");
    lines.push(`- **AIO:** ${serp.aio_present ? "sí" : "no"}`);
    lines.push(`- **Cita marca:** ${serp.brand_cited ? "sí" : "no"}`);
    lines.push(`- **Rank:** ${serp.aio_rank_absolute ?? "—"}`);
    if (serp.keyword) lines.push(`- **keyword:** ${serp.keyword}`);
  } else {
    lines.push("### Google AIO (SERP)");
    lines.push("_Sin datos SERP para este prompt._");
  }
  lines.push("");
  lines.push("### LLM (chat)");
  lines.push(`- **Respuestas:** ${llm.length}`);
  lines.push(`- **Mentions:** ${mentioned}`);
  lines.push(`- **Citations:** ${cited}`);
  lines.push(`- **Con fuentes:** ${withSources}`);
  lines.push("");

  if (serp) {
    lines.push("## Google AIO");
    lines.push("");
    lines.push(`- **fecha:** ${serp.snapshot_date}`);
    lines.push(`- **run:** ${serp.run_id}`);
    lines.push("");
    if (serp.aio_text) {
      lines.push("### Respuesta AIO");
      lines.push("");
      lines.push(serp.aio_text.trim());
      lines.push("");
    }
    if (serp.competitors.length > 0) {
      lines.push("### Competidores detectados");
      lines.push("");
      lines.push(listOrNone(serp.competitors));
      lines.push("");
    }
    if (serp.references.length > 0) {
      lines.push("### Fuentes");
      lines.push("");
      lines.push(serp.references.map(formatSource).join("\n"));
      lines.push("");
    }
  }

  for (const r of llm) {
    const title = r.model ? `${r.engine} (${r.model})` : r.engine;
    const signal = r.brand_cited
      ? "citation"
      : r.brand_mentioned
        ? "mention"
        : r.mention_signal;
    lines.push(`## ${title}`);
    lines.push("");
    lines.push(`- **signal:** ${signal}`);
    lines.push(`- **fecha:** ${r.snapshot_date}`);
    lines.push(`- **run:** ${r.run_id}`);
    lines.push(`- **fuentes:** ${r.sources?.length ? r.sources.length : "sin fuentes"}`);
    lines.push("");
    if (r.response_text) {
      lines.push("### Respuesta");
      lines.push("");
      lines.push(r.response_text.trim());
      lines.push("");
    } else {
      lines.push("_Sin texto._");
      lines.push("");
    }
    if (r.competitors.length > 0) {
      lines.push("### Competidores");
      lines.push("");
      lines.push(listOrNone(r.competitors));
      lines.push("");
    }
    if (r.sources.length > 0) {
      lines.push("### Fuentes");
      lines.push("");
      lines.push(r.sources.map(formatSource).join("\n"));
      lines.push("");
    }
  }

  if (!serp && llm.length === 0) {
    lines.push("_Sin datos de ingesta para este prompt todavía._");
    lines.push("");
  }

  return lines.join("\n").trimEnd() + "\n";
}

/** Sanitize a string for use in a download filename. */
function safeFilenamePart(value: string): string {
  return value.replace(/[^a-zA-Z0-9._-]+/g, "_").replace(/^_+|_+$/g, "") || "prompt";
}

export function promptDetailFilename(detail: PromptDetail): string {
  const id = safeFilenamePart(detail.prompt.prompt_id);
  const period = safeFilenamePart(detail.run_id || detail.week || "latest");
  return `aeo-prompt-${id}-${period}.md`;
}
