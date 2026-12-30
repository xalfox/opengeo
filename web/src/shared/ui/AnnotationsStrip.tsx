import { useEffect, useState } from "react";
import { api } from "../api/api";

const LEAD_KINDS = new Set(["manual", "publication", "promotion"]);

type Note = { id: number; week?: string; note: string; kind: string };

type Props = {
  /** When set, the strip only shows human notes for this period and the previous one. */
  period?: string | null;
  previousPeriod?: string | null;
  /** Bump after a note is saved so the strip refetches. */
  revision?: number;
};

export function AnnotationsStrip({ period, previousPeriod, revision = 0 }: Props = {}) {
  const [items, setItems] = useState<Note[]>([]);

  useEffect(() => {
    let cancelled = false;
    void api
      .annotations()
      .then((res) => {
        if (!cancelled) setItems(res.items || []);
      })
      .catch(() => {
        if (!cancelled) setItems([]);
      });
    return () => {
      cancelled = true;
    };
  }, [revision]);

  const scoped = period
    ? items.filter((item) => item.week === period || item.week === previousPeriod)
    : items;
  const lead = scoped.filter((item) => LEAD_KINDS.has(item.kind));
  if (!lead.length) return null;
  return (
    <p style={{ margin: "8px 0", fontSize: 13 }}>
      Notas:{" "}
      {lead
        .slice(0, 3)
        .map((item) => `${item.week || "—"} ${item.note}`)
        .join(" · ")}
    </p>
  );
}
