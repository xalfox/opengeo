import type { ReactNode } from "react";
import { theme } from "../theme";
import { EmptyState } from "./EmptyState";
import { InfoTip } from "./InfoTip";
import { Sparkline } from "./Sparkline";

export type KpiCardItem = {
  key: string;
  label: string;
  value: string;
  hint?: string;
  big?: boolean;
  secondary?: boolean;
  warn?: boolean;
  metricId?: string;
  spark?: number[];
};

type Props = {
  title?: string;
  subtitle?: string;
  cards: KpiCardItem[];
  loading?: boolean;
  emptyMessage?: string;
  footer?: ReactNode;
};

export function KpiCardGrid({
  title,
  subtitle,
  cards,
  loading,
  emptyMessage = "Sin datos",
  footer,
}: Props) {
  if (loading && !cards.length) {
    return (
      <section style={styles.wrap}>
        <div style={styles.skeletonRow}>
          <div style={styles.skeleton} />
          <div style={styles.skeleton} />
          <div style={styles.skeleton} />
        </div>
        <EmptyState>Cargando datos…</EmptyState>
      </section>
    );
  }

  if (!cards.length) {
    return (
      <section style={styles.wrap}>
        {title ? <h2 style={styles.h2}>{title}</h2> : null}
        <EmptyState>{emptyMessage}</EmptyState>
      </section>
    );
  }

  return (
    <section style={styles.wrap}>
      {(title || subtitle) && (
        <div style={styles.head}>
          {title ? <h2 style={styles.h2}>{title}</h2> : null}
          {subtitle ? <span style={styles.week}>{subtitle}</span> : null}
        </div>
      )}
      <div style={styles.grid}>
        {cards.map((c) => (
          <article
            key={c.key}
            style={{
              ...styles.card,
              ...(c.big ? styles.cardBig : c.secondary ? styles.cardSecondary : styles.cardPrimary),
              ...(c.warn && !c.big ? styles.cardWarn : null),
            }}
          >
            <div style={styles.labelRow}>
              <span style={styles.label}>{c.label}</span>
              {c.metricId ? <InfoTip metricId={c.metricId} /> : null}
            </div>
            <strong style={{ ...styles.value, ...(c.big ? styles.valueBig : null) }}>{c.value}</strong>
            {c.hint ? <span style={styles.hint}>{c.hint}</span> : null}
            {c.spark && c.spark.length > 1 ? (
              <div style={styles.sparkWrap}>
                <Sparkline
                  values={c.spark}
                  stroke={c.big ? theme.lime300 : theme.green400}
                  fill={c.big ? theme.lime300 : theme.green400}
                />
              </div>
            ) : null}
          </article>
        ))}
      </div>
      {footer}
    </section>
  );
}

const styles: Record<string, React.CSSProperties> = {
  wrap: {
    background: theme.white,
    border: `1px solid ${theme.gray300}`,
    borderRadius: theme.radius.md,
    padding: theme.space.xl,
    display: "grid",
    gap: theme.space.md,
  },
  head: { display: "flex", justifyContent: "space-between", alignItems: "baseline", gap: 8 },
  h2: { margin: 0, fontSize: theme.type.section, color: theme.green400, fontWeight: 600 },
  week: { fontSize: theme.type.kicker, color: theme.black, opacity: 0.6 },
  grid: {
    display: "grid",
    gridTemplateColumns: "repeat(auto-fit, minmax(200px, 1fr))",
    gap: theme.space.md,
  },
  card: {
    borderRadius: theme.radius.sm,
    padding: "14px 16px",
    display: "grid",
    gap: 6,
    minHeight: 108,
    alignContent: "start",
  },
  cardPrimary: {
    background: theme.gray100,
  },
  cardSecondary: {
    background: theme.white,
    border: `1px solid ${theme.gray300}`,
  },
  cardBig: { background: theme.green400, color: theme.white },
  cardWarn: { background: theme.warn, color: theme.warnText },
  labelRow: { display: "flex", alignItems: "center", gap: 4 },
  label: {
    fontSize: theme.type.kicker,
    textTransform: "uppercase",
    letterSpacing: "0.04em",
    opacity: 0.75,
    fontWeight: 600,
  },
  value: { fontSize: theme.type.kpiValue, fontVariantNumeric: "tabular-nums", lineHeight: 1.1, fontWeight: 600 },
  valueBig: { color: theme.lime300 },
  hint: { fontSize: 12, opacity: 0.7 },
  sparkWrap: { marginTop: 4 },
  skeletonRow: { display: "grid", gridTemplateColumns: "repeat(3, 1fr)", gap: 10 },
  skeleton: {
    height: 88,
    borderRadius: theme.radius.sm,
    background: `linear-gradient(90deg, ${theme.gray100} 25%, #eee 50%, ${theme.gray100} 75%)`,
  },
};
