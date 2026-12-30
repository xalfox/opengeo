import { describe, expect, it, vi } from "vitest";
import {
  asArray,
  normalizeCompetitorPage,
  normalizeLeaderboard,
  warnMalformed,
} from "./normalize";

describe("asArray", () => {
  it("returns arrays as-is", () => {
    expect(asArray([1, 2])).toEqual([1, 2]);
  });
  it("coerces non-arrays to empty", () => {
    expect(asArray(null)).toEqual([]);
    expect(asArray({ items: [] })).toEqual([]);
    expect(asArray("x")).toEqual([]);
  });
});

describe("normalizeCompetitorPage", () => {
  it("accepts paginated shape", () => {
    const { page, malformed } = normalizeCompetitorPage({
      items: [{ domain: "a.com" }],
      total: 3,
      limit: 50,
      offset: 0,
    });
    expect(malformed).toBe(false);
    expect(page.items).toHaveLength(1);
    expect(page.total).toBe(3);
  });

  it("wraps legacy bare array", () => {
    const { page, malformed } = normalizeCompetitorPage([{ domain: "a.com" }], {
      limit: 10,
      offset: 0,
    });
    expect(malformed).toBe(false);
    expect(page.items).toHaveLength(1);
    expect(page.total).toBe(1);
    expect(page.limit).toBe(10);
  });

  it("handles empty page", () => {
    const { page, malformed } = normalizeCompetitorPage({
      items: [],
      total: 0,
      limit: 50,
      offset: 0,
    });
    expect(malformed).toBe(false);
    expect(page.items).toEqual([]);
    expect(page.total).toBe(0);
  });

  it("marks malformed object without items", () => {
    const { page, malformed, shapeKeys } = normalizeCompetitorPage({ foo: 1 });
    expect(malformed).toBe(true);
    expect(page.items).toEqual([]);
    expect(shapeKeys).toContain("foo");
  });
});

describe("normalizeLeaderboard", () => {
  it("extracts leaderboard from kpi object", () => {
    expect(normalizeLeaderboard({ leaderboard: [{ domain: "x" }] })).toEqual([{ domain: "x" }]);
  });
  it("accepts bare array", () => {
    expect(normalizeLeaderboard([{ domain: "x" }])).toEqual([{ domain: "x" }]);
  });
});

describe("warnMalformed", () => {
  it("logs endpoint and shape keys without throwing", () => {
    const spy = vi.spyOn(console, "warn").mockImplementation(() => {});
    warnMalformed("/api/competitors/new", ["items"]);
    expect(spy).toHaveBeenCalled();
    spy.mockRestore();
  });
});
