import type { PresentationRateBlock } from "../../shared/api/api";

/** Orden canónico de motores (igual que el backend); desconocidos al final. */
export const ENGINE_ORDER = ["google_aio", "chatgpt", "gemini", "perplexity"];

export function sortEngines(engines: Iterable<string>): string[] {
  const list = Array.from(engines);
  const known = ENGINE_ORDER.filter((e) => list.includes(e));
  const rest = list.filter((e) => !ENGINE_ORDER.includes(e)).sort();
  return [...known, ...rest];
}

const ENGINE_LABELS: Record<string, string> = {
  google_aio: "Google AIO",
  chatgpt: "ChatGPT",
  gemini: "Gemini",
  perplexity: "Perplexity",
};

export function engineLabel(engine: string): string {
  return ENGINE_LABELS[engine] ?? engine;
}

/** p (0-1) → "12,3 %". Sin dato → "—". */
export function pct(p: number | null | undefined, decimals = 1): string {
  if (typeof p !== "number" || !Number.isFinite(p)) return "—";
  return `${(p * 100).toFixed(decimals).replace(".", ",")} %`;
}

/** Bloque de rate completo: "12,3 % · IC95% 8,1–17,2". */
export function pctWithCi(block: PresentationRateBlock, decimals = 1): string {
  const main = pct(block.p, decimals);
  if (block.lo == null || block.hi == null) return main;
  return `${main} · IC95% ${(block.lo * 100).toFixed(decimals).replace(".", ",")}–${(block.hi * 100)
    .toFixed(decimals)
    .replace(".", ",")}`;
}

/** Delta en puntos porcentuales → "▲ +1,2 pp" (null → null, nunca flecha). */
export function deltaPpLabel(deltaPp: number | null | undefined): string | null {
  if (typeof deltaPp !== "number" || !Number.isFinite(deltaPp)) return null;
  const arrow = deltaPp > 0.05 ? "▲" : deltaPp < -0.05 ? "▼" : "—";
  const sign = deltaPp > 0 ? "+" : deltaPp < 0 ? "−" : "";
  return `${arrow} ${sign}${Math.abs(deltaPp).toFixed(1).replace(".", ",")} pp`;
}

export function deltaTone(deltaPp: number | null | undefined): "up" | "down" | "flat" {
  if (typeof deltaPp !== "number") return "flat";
  if (deltaPp > 0.05) return "up";
  if (deltaPp < -0.05) return "down";
  return "flat";
}

/** Etiqueta user-facing de la especialidad (el término "cluster" nunca se muestra). */
export function especialidadLabel(cluster: string | null | undefined): string {
  if (!cluster) return "Sin especialidad";
  return cluster === "brand" ? "Marca" : cluster;
}
