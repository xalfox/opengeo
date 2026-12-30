import { theme } from "../theme";

type Props = {
  rows?: number;
  cols?: number;
  label?: string;
};

/** Lightweight table placeholder — use instead of "Sin datos…" while loading. */
export function TableSkeleton({ rows = 6, cols = 5, label = "Cargando…" }: Props) {
  return (
    <div style={styles.wrap} role="status" aria-busy="true" aria-label={label}>
      <div style={styles.bar} />
      {Array.from({ length: rows }, (_, r) => (
        <div key={r} style={styles.row}>
          {Array.from({ length: cols }, (_, c) => (
            <div
              key={c}
              style={{
                ...styles.cell,
                width: c === 0 ? "28%" : `${Math.max(10, 72 / (cols - 1))}%`,
                opacity: 0.55 + ((r + c) % 3) * 0.1,
              }}
            />
          ))}
        </div>
      ))}
    </div>
  );
}

const styles: Record<string, React.CSSProperties> = {
  wrap: { display: "grid", gap: 8, padding: "4px 0" },
  bar: {
    height: 14,
    width: "40%",
    borderRadius: 4,
    background: `linear-gradient(90deg, ${theme.gray100} 0%, ${theme.gray300} 50%, ${theme.gray100} 100%)`,
    backgroundSize: "200% 100%",
    animation: "aeo-skel 1.2s ease-in-out infinite",
  },
  row: { display: "flex", gap: 8 },
  cell: {
    height: 12,
    borderRadius: 4,
    background: theme.gray100,
  },
};
