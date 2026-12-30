import { useCallback, useEffect, useState } from "react";
import { api, type SavedView } from "../api/api";
import { theme } from "../theme";

type Props = {
  scope: "prompts" | "gaps" | "competitors";
  filters: Record<string, unknown>;
  onApply: (filters: Record<string, unknown>) => void;
};

export function SavedViewsBar({ scope, filters, onApply }: Props) {
  const [items, setItems] = useState<SavedView[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const reload = useCallback(() => {
    api
      .savedViews(scope)
      .then((r) => setItems(r.items || []))
      .catch(() => setItems([]));
  }, [scope]);

  useEffect(() => {
    reload();
  }, [reload]);

  async function saveCurrent() {
    const name = window.prompt("Nombre de la vista");
    if (!name) return;
    setBusy(true);
    setError(null);
    try {
      await api.createSavedView({ name, scope, filters });
      reload();
    } catch (e) {
      setError(e instanceof Error ? e.message : "No se pudo guardar");
    } finally {
      setBusy(false);
    }
  }

  async function remove(id: string) {
    if (!window.confirm("¿Borrar esta vista?")) return;
    setBusy(true);
    try {
      await api.deleteSavedView(id);
      reload();
    } catch (e) {
      setError(e instanceof Error ? e.message : "No se pudo borrar");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div style={styles.wrap}>
      <span style={styles.label}>Vistas</span>
      <select
        style={styles.select}
        disabled={busy || items.length === 0}
        defaultValue=""
        onChange={(e) => {
          const id = e.target.value;
          e.target.value = "";
          const hit = items.find((v) => v.id === id);
          if (hit) onApply(hit.filters || {});
        }}
      >
        <option value="">Aplicar…</option>
        {items.map((v) => (
          <option key={v.id} value={v.id}>
            {v.name}
          </option>
        ))}
      </select>
      <button type="button" style={styles.btn} disabled={busy} onClick={() => void saveCurrent()}>
        Guardar vista
      </button>
      {items.length > 0 && (
        <select
          style={styles.select}
          disabled={busy}
          defaultValue=""
          onChange={(e) => {
            const id = e.target.value;
            e.target.value = "";
            if (id) void remove(id);
          }}
        >
          <option value="">Borrar…</option>
          {items.map((v) => (
            <option key={v.id} value={v.id}>
              {v.name}
            </option>
          ))}
        </select>
      )}
      {error && <span style={styles.err}>{error}</span>}
    </div>
  );
}

const styles: Record<string, React.CSSProperties> = {
  wrap: { display: "flex", flexWrap: "wrap", gap: 8, alignItems: "center", margin: "4px 0 8px" },
  label: { fontSize: 12, color: "#445", fontWeight: 600 },
  select: { fontSize: 13, padding: "4px 8px", border: `1px solid ${theme.gray300}`, borderRadius: 6 },
  btn: {
    fontSize: 13,
    padding: "4px 10px",
    border: `1px solid ${theme.gray300}`,
    borderRadius: 6,
    background: theme.white,
    cursor: "pointer",
  },
  err: { fontSize: 12, color: "#8a1f1f" },
};
