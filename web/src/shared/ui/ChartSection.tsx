import type { ReactNode } from "react";
import { theme } from "../theme";

type Props = {
  title: string;
  subtitle?: string;
  actions?: ReactNode;
  children: ReactNode;
  height?: number;
};

/** Shared card chrome for chart sections. */
export function ChartSection({ title, subtitle, actions, children, height = 320 }: Props) {
  return (
    <section style={styles.wrap}>
      <div style={styles.head}>
        <div>
          <h3 style={styles.title}>{title}</h3>
          {subtitle ? <p style={styles.subtitle}>{subtitle}</p> : null}
        </div>
        {actions}
      </div>
      <div style={{ ...styles.body, minHeight: height }}>{children}</div>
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
  head: {
    display: "flex",
    justifyContent: "space-between",
    alignItems: "flex-start",
    gap: 12,
    flexWrap: "wrap",
  },
  title: {
    margin: 0,
    fontSize: theme.type.section,
    color: theme.green400,
    fontWeight: 600,
  },
  subtitle: { margin: "4px 0 0", fontSize: theme.type.kicker, opacity: 0.65 },
  body: { width: "100%" },
};
