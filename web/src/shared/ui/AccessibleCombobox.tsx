import { useEffect, useId, useMemo, useRef, useState } from "react";
import { theme } from "../theme";

export type ComboboxOption = {
  id: string;
  label: string;
  searchText?: string;
};

type Props = {
  options: ComboboxOption[];
  value: string;
  onChange: (id: string) => void;
  placeholder?: string;
  disabled?: boolean;
  maxVisible?: number;
  label?: string;
};

/**
 * Lightweight accessible combobox (no new deps).
 * Keyboard: ArrowUp/Down, Enter, Escape. aria-expanded / aria-activedescendant.
 */
export function AccessibleCombobox({
  options,
  value,
  onChange,
  placeholder = "Buscar…",
  disabled,
  maxVisible = 50,
  label,
}: Props) {
  const listId = useId();
  const inputId = useId();
  const [query, setQuery] = useState("");
  const [open, setOpen] = useState(false);
  const [activeIndex, setActiveIndex] = useState(0);
  const wrapRef = useRef<HTMLDivElement>(null);

  const selected = options.find((o) => o.id === value);

  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase();
    if (!q) return options;
    return options.filter((o) => {
      const hay = `${o.id} ${o.label} ${o.searchText ?? ""}`.toLowerCase();
      return hay.includes(q);
    });
  }, [options, query]);

  const visible = filtered.slice(0, maxVisible);
  const truncated = filtered.length > maxVisible;

  useEffect(() => {
    function onDoc(e: MouseEvent) {
      if (!wrapRef.current?.contains(e.target as Node)) setOpen(false);
    }
    document.addEventListener("mousedown", onDoc);
    return () => document.removeEventListener("mousedown", onDoc);
  }, []);

  useEffect(() => {
    setActiveIndex(0);
  }, [query]);

  function select(id: string) {
    onChange(id);
    const opt = options.find((o) => o.id === id);
    setQuery(opt?.label ?? id);
    setOpen(false);
  }

  function onKeyDown(e: React.KeyboardEvent<HTMLInputElement>) {
    if (e.key === "ArrowDown") {
      e.preventDefault();
      setOpen(true);
      setActiveIndex((i) => Math.min(i + 1, Math.max(0, visible.length - 1)));
    } else if (e.key === "ArrowUp") {
      e.preventDefault();
      setOpen(true);
      setActiveIndex((i) => Math.max(i - 1, 0));
    } else if (e.key === "Enter") {
      e.preventDefault();
      if (open && visible[activeIndex]) select(visible[activeIndex].id);
    } else if (e.key === "Escape") {
      e.preventDefault();
      setOpen(false);
    }
  }

  const activeId =
    open && visible[activeIndex] ? `${listId}-opt-${visible[activeIndex].id}` : undefined;

  return (
    <div ref={wrapRef} style={styles.wrap}>
      {label && (
        <label htmlFor={inputId} style={styles.label}>
          {label}
        </label>
      )}
      <input
        id={inputId}
        role="combobox"
        aria-expanded={open}
        aria-controls={listId}
        aria-activedescendant={activeId}
        aria-autocomplete="list"
        disabled={disabled}
        placeholder={placeholder}
        value={open || query ? query : selected?.label ?? ""}
        onChange={(e) => {
          setQuery(e.target.value);
          setOpen(true);
        }}
        onFocus={() => {
          setOpen(true);
          if (!query && selected) setQuery(selected.label);
        }}
        onKeyDown={onKeyDown}
        style={styles.input}
      />
      {open && (
        <ul id={listId} role="listbox" style={styles.list}>
          {visible.length === 0 && (
            <li style={styles.empty} role="presentation">
              Sin resultados. Refina la búsqueda.
            </li>
          )}
          {visible.map((o, i) => (
            <li
              key={o.id}
              id={`${listId}-opt-${o.id}`}
              role="option"
              aria-selected={o.id === value}
              style={{
                ...styles.option,
                ...(i === activeIndex ? styles.optionActive : {}),
                ...(o.id === value ? styles.optionSelected : {}),
              }}
              onMouseEnter={() => setActiveIndex(i)}
              onMouseDown={(e) => {
                e.preventDefault();
                select(o.id);
              }}
            >
              {o.label}
            </li>
          ))}
          {truncated && (
            <li style={styles.more} role="presentation">
              Mostrando {maxVisible} de {filtered.length}. Refina la búsqueda.
            </li>
          )}
        </ul>
      )}
    </div>
  );
}

const styles: Record<string, React.CSSProperties> = {
  wrap: { position: "relative", display: "flex", flexDirection: "column", gap: 4 },
  label: { fontSize: 12, color: "#445" },
  input: {
    padding: "8px 10px",
    borderRadius: 8,
    border: `1px solid ${theme.gray300}`,
    fontSize: 14,
    fontFamily: theme.font,
    width: "100%",
    boxSizing: "border-box",
  },
  list: {
    position: "absolute",
    zIndex: 20,
    top: "100%",
    left: 0,
    right: 0,
    margin: "4px 0 0",
    padding: 4,
    listStyle: "none",
    maxHeight: 240,
    overflowY: "auto",
    background: theme.white,
    border: `1px solid ${theme.gray300}`,
    borderRadius: 8,
    boxShadow: "0 4px 12px rgba(0,0,0,0.08)",
  },
  option: {
    padding: "8px 10px",
    borderRadius: 6,
    fontSize: 13,
    cursor: "pointer",
  },
  optionActive: { background: theme.gray100 },
  optionSelected: { fontWeight: 700 },
  empty: { padding: "10px", fontSize: 12, color: "#556" },
  more: { padding: "8px 10px", fontSize: 11, color: "#556", borderTop: `1px solid ${theme.gray100}` },
};
