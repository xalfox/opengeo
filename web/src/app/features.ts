/** Product feature registry — same ids as app/aeo/features.py */

export type FeatureKind = "core" | "optional";

export type FeatureDef = {
  id: string;
  kind: FeatureKind;
  /** Path shown in the SPA. Null = no nav item of its own. */
  path: string | null;
  /** When false, route redirects to /today and nav hides the item. */
  enabled: boolean;
};

const envFlag = (name: string): boolean | null => {
  const env = (import.meta as unknown as { env?: Record<string, string | undefined> }).env ?? {};
  const raw = (env[name] || "").trim().toLowerCase();
  if (!raw) return null;
  if (["1", "true", "yes", "on"].includes(raw)) return true;
  if (["0", "false", "no", "off"].includes(raw)) return false;
  return null;
};

/** Optional features default off. Set VITE_FEATURE_BRAND_INDEX=1 to enable. */
function optionalEnabled(id: string, envKey: string): boolean {
  const flag = envFlag(envKey);
  if (flag === false) return false;
  if (flag === true) return true;
  return false;
}

export const FEATURES: FeatureDef[] = [
  { id: "auth", kind: "core", path: null, enabled: true },
  { id: "markets", kind: "core", path: "/settings", enabled: true },
  { id: "today", kind: "core", path: "/today", enabled: true },
  { id: "opportunities", kind: "core", path: "/opportunities", enabled: true },
  { id: "visibility", kind: "core", path: "/visibility", enabled: true },
  { id: "executive", kind: "core", path: "/executive", enabled: true },
  { id: "citations", kind: "core", path: "/citations", enabled: true },
  {
    id: "brand_index",
    kind: "optional",
    path: "/brand-citations",
    enabled: optionalEnabled("brand_index", "VITE_FEATURE_BRAND_INDEX"),
  },
  { id: "topics", kind: "core", path: "/topics", enabled: true },
  { id: "detail", kind: "core", path: "/detail", enabled: true },
  { id: "competitors", kind: "core", path: "/competitors", enabled: true },
  { id: "prompts", kind: "core", path: "/prompts", enabled: true },
  { id: "runs", kind: "core", path: "/runs", enabled: true },
  { id: "live", kind: "core", path: "/live", enabled: true },
  { id: "settings", kind: "core", path: "/settings", enabled: true },
  { id: "share", kind: "core", path: "/share", enabled: true },
];

const byPath = new Map(
  FEATURES.filter((f) => f.path).map((f) => [f.path as string, f]),
);

export function isFeaturePathEnabled(pathname: string): boolean {
  const feature = byPath.get(pathname);
  if (!feature) return true;
  return feature.enabled;
}

export function isFeatureEnabled(id: string): boolean {
  return FEATURES.find((f) => f.id === id)?.enabled ?? false;
}
