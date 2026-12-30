import { theme } from "../../shared/theme";

export type PrefixOption = { value: string; label: string };

/** Punto 8: filtros por prefijo de prompt_id (h2_, ai_res, ai_rev, br_, ge_, live_). */
export const PREFIX_OPTIONS: PrefixOption[] = [
  { value: "", label: "Todos" },
  { value: "h2", label: "h2" },
  { value: "ai_res", label: "AI res" },
  { value: "ai_rev", label: "AI rev" },
  { value: "br", label: "br" },
  { value: "ge", label: "ge" },
  { value: "live", label: "live" },
];

type Props = {
  value: string;
  onChange: (value: string) => void;
};

export function PrefixChips({ value, onChange }: Props) {
  return (
    <div style={styles.wrap} role="group" aria-label="Filtro por tipo de prompt">
      <span style={styles.label}>Tipo de prompt</span>
      <div style={styles.chips}>
        {PREFIX_OPTIONS.map((opt) => {
          const active = value === opt.value;
          return (
            <button
              key={opt.value || "all"}
              type="button"
              style={{
                ...styles.chip,
                background: active ? theme.green400 : theme.white,
                color: active ? theme.white : theme.black,
                fontWeight: active ? 600 : 400,
              }}
              onClick={() => onChange(opt.value)}
            >
              {opt.label}
            </button>
          );
        })}
      </div>
    </div>
  );
}

const styles: Record<string, React.CSSProperties> = {
  wrap: {
    display: "flex",
    alignItems: "center",
    flexWrap: "wrap",
    gap: 10,
    background: theme.white,
    border: `1px solid ${theme.gray300}`,
    borderRadius: 12,
    padding: "8px 12px",
  },
  label: { fontSize: 12, fontWeight: 700, color: theme.green400 },
  chips: { display: "flex", gap: 6, flexWrap: "wrap" },
  chip: {
    fontSize: 12,
    border: `1px solid ${theme.gray300}`,
    borderRadius: 999,
    padding: "4px 12px",
    cursor: "pointer",
    fontFamily: theme.font,
  },
};
