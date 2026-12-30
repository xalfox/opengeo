import type { ReactNode } from "react";
import { theme } from "../theme";

type Props = {
  kicker?: string;
  title: string;
  description?: string;
  actions?: ReactNode;
};

/** Unified page header for all dashboard tabs (design tokens). */
export function PageHeader({ kicker, title, description, actions }: Props) {
  return (
    <header style={styles.wrap}>
      <div style={styles.text}>
        {kicker ? <p style={styles.kicker}>{kicker}</p> : null}
        <h2 style={styles.title}>{title}</h2>
        {description ? <p style={styles.description}>{description}</p> : null}
      </div>
      {actions ? <div style={styles.actions}>{actions}</div> : null}
    </header>
  );
}

const styles: Record<string, React.CSSProperties> = {
  wrap: {
    background: theme.white,
    border: `1px solid ${theme.gray300}`,
    borderRadius: theme.radius.md,
    padding: "16px 20px",
    display: "flex",
    justifyContent: "space-between",
    alignItems: "flex-start",
    gap: 16,
    flexWrap: "wrap",
  },
  text: { display: "grid", gap: 4, minWidth: 200, flex: 1 },
  kicker: {
    margin: 0,
    fontSize: theme.type.kicker,
    textTransform: "uppercase",
    letterSpacing: "0.04em",
    color: theme.green400,
    opacity: 0.75,
  },
  title: {
    margin: 0,
    fontSize: theme.type.pageTitle,
    color: theme.green400,
    fontWeight: 600,
  },
  description: {
    margin: 0,
    fontSize: 13,
    color: theme.black,
    opacity: 0.7,
    maxWidth: 640,
  },
  actions: {
    display: "flex",
    flexWrap: "wrap",
    gap: 8,
    alignItems: "center",
  },
};
