import type { Competitor, CompetitorPage } from "./api";

/** Coerce unknown values to a safe array. Never throws. */
export function asArray<T>(value: unknown): T[] {
  return Array.isArray(value) ? (value as T[]) : [];
}

export type NormalizeCompetitorPageResult = {
  page: CompetitorPage;
  malformed: boolean;
  shapeKeys: string[];
};

function shapeKeysOf(value: unknown): string[] {
  if (value == null) return ["null"];
  if (Array.isArray(value)) return ["array"];
  if (typeof value === "object") return Object.keys(value as object).slice(0, 12);
  return [typeof value];
}

/**
 * Normalize /api/competitors/new responses.
 * Accepts paginated `{ items, total, limit, offset }` or a legacy bare array.
 */
export function normalizeCompetitorPage(
  value: unknown,
  defaults: { limit?: number; offset?: number } = {},
): NormalizeCompetitorPageResult {
  const limit = defaults.limit ?? 50;
  const offset = defaults.offset ?? 0;
  const keys = shapeKeysOf(value);

  if (Array.isArray(value)) {
    return {
      page: { items: value as Competitor[], total: value.length, limit, offset },
      malformed: false,
      shapeKeys: keys,
    };
  }

  if (value && typeof value === "object") {
    const obj = value as Record<string, unknown>;
    if (Array.isArray(obj.items)) {
      const total = typeof obj.total === "number" ? obj.total : obj.items.length;
      return {
        page: {
          items: obj.items as Competitor[],
          total,
          limit: typeof obj.limit === "number" ? obj.limit : limit,
          offset: typeof obj.offset === "number" ? obj.offset : offset,
        },
        malformed: false,
        shapeKeys: keys,
      };
    }
  }

  return {
    page: { items: [], total: 0, limit, offset },
    malformed: true,
    shapeKeys: keys,
  };
}

export function normalizeLeaderboard(value: unknown): unknown[] {
  if (value && typeof value === "object" && !Array.isArray(value)) {
    const lb = (value as { leaderboard?: unknown }).leaderboard;
    return asArray(lb);
  }
  return asArray(value);
}

export function warnMalformed(endpoint: string, shapeKeys: string[]): void {
  console.warn(`[aeo] malformed response from ${endpoint}`, { shapeKeys });
}
