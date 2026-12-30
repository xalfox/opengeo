import { useCallback, useEffect, useState } from "react";
import { api, getActiveMarket, type ClusterCatalog } from "../../shared/api/api";
import { UNCLUSTERED_ID, UNCLUSTERED_LABEL, isVirtualCluster } from "../../shared/clusters";
import { theme } from "../../shared/theme";
import { DataTable } from "../../shared/ui/DataTable";

type Props = {
  onChanged: () => Promise<void>;
};

type EditState = {
  label: string;
  terms: string;
  sort_order: number;
};

export function ClusterManager({ onChanged }: Props) {
  const [clusters, setClusters] = useState<ClusterCatalog[]>([]);
  const [newId, setNewId] = useState("");
  const [newLabel, setNewLabel] = useState("");
  const [newTerms, setNewTerms] = useState("");
  const [editingId, setEditingId] = useState<string | null>(null);
  const [edit, setEdit] = useState<EditState>({ label: "", terms: "", sort_order: 0 });
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [message, setMessage] = useState<string | null>(null);

  const load = useCallback(async () => {
    setClusters(await api.promptClusters());
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  async function withBusy(id: string, fn: () => Promise<void>) {
    setBusy(id);
    setError(null);
    setMessage(null);
    try {
      await fn();
      await load();
      await onChanged();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Error");
    } finally {
      setBusy(null);
    }
  }

  async function handleCreate() {
    if (!newLabel.trim()) {
      setError("El nombre del cluster es obligatorio");
      return;
    }
    const terms = newTerms
      .split(",")
      .map((t) => t.trim())
      .filter(Boolean);
    await withBusy("create", async () => {
      await api.createCluster({
        id: newId.trim() || undefined,
        label: newLabel.trim(),
        terms,
      });
      setNewId("");
      setNewLabel("");
      setNewTerms("");
      setMessage("Cluster creado");
    });
  }

  function startEdit(c: ClusterCatalog) {
    setEditingId(c.id);
    setEdit({
      label: c.label,
      terms: (c.terms ?? []).join(", "),
      sort_order: c.sort_order ?? 0,
    });
  }

  async function saveEdit(clusterId: string) {
    const terms = edit.terms
      .split(",")
      .map((t) => t.trim())
      .filter(Boolean);
    await withBusy(clusterId, async () => {
      await api.updateCluster(clusterId, {
        label: edit.label.trim(),
        terms,
        sort_order: edit.sort_order,
      });
      setEditingId(null);
      setMessage("Cluster actualizado");
    });
  }

  async function handleDelete(clusterId: string) {
    if (!confirm(`¿Eliminar cluster "${clusterId}"? Los prompts pasarán a "${UNCLUSTERED_LABEL}".`)) return;
    await withBusy(clusterId, async () => {
      const res = await api.deleteCluster(clusterId);
      setMessage(res.message);
    });
  }

  const managed = clusters.filter((c) => !isVirtualCluster(c));

  return (
    <section style={styles.card}>
      <h2 style={styles.h2}>Grupos de este mercado</h2>
      {getActiveMarket() !== "es" && managed.length === 0 && (
        <p style={styles.help}>Ningún grupo todavía. Se crean al investigar, solo para este mercado.</p>
      )}
      <p style={styles.help}>
        Crea, edita o elimina clusters. Los prompts sin cluster aparecen como <strong>{UNCLUSTERED_LABEL}</strong>.
      </p>
      {error && <p style={styles.error}>{error}</p>}
      {message && <p style={styles.ok}>{message}</p>}

      <div style={styles.createRow}>
        <label style={styles.label}>
          ID (opcional)
          <input
            value={newId}
            onChange={(e) => setNewId(e.target.value)}
            placeholder="mi-cluster"
            style={styles.input}
          />
        </label>
        <label style={styles.label}>
          Nombre
          <input
            value={newLabel}
            onChange={(e) => setNewLabel(e.target.value)}
            placeholder="Mi cluster"
            style={styles.input}
          />
        </label>
        <label style={styles.label}>
          Términos (coma)
          <input
            value={newTerms}
            onChange={(e) => setNewTerms(e.target.value)}
            placeholder="react, frontend"
            style={styles.input}
          />
        </label>
        <button onClick={handleCreate} disabled={busy === "create"} style={styles.primaryBtn}>
          Crear cluster
        </button>
      </div>

      <DataTable>
<table className="data-table">
        <thead>
          <tr>
            <th style={styles.th}>ID</th>
            <th style={styles.th}>Nombre</th>
            <th style={styles.th}>Términos</th>
            <th style={styles.th}>Prompts</th>
            <th style={styles.th}>Orden</th>
            <th style={styles.th}></th>
          </tr>
        </thead>
        <tbody>
          {clusters.map((c) =>
            isVirtualCluster(c) ? (
              <tr key="__unclustered__">
                <td style={styles.tdMono}>{UNCLUSTERED_ID || "—"}</td>
                <td style={styles.td}>
                  <em>{UNCLUSTERED_LABEL}</em>
                </td>
                <td style={styles.td}>—</td>
                <td className="num">{c.prompt_count ?? 0}</td>
                <td style={styles.td}>—</td>
                <td style={styles.td}></td>
              </tr>
            ) : editingId === c.id ? (
              <tr key={c.id}>
                <td style={styles.tdMono}>{c.id}</td>
                <td style={styles.td}>
                  <input
                    value={edit.label}
                    onChange={(e) => setEdit({ ...edit, label: e.target.value })}
                    style={styles.input}
                  />
                </td>
                <td style={styles.td}>
                  <input
                    value={edit.terms}
                    onChange={(e) => setEdit({ ...edit, terms: e.target.value })}
                    style={styles.input}
                  />
                </td>
                <td className="num">{c.prompt_count ?? 0}</td>
                <td style={styles.td}>
                  <input
                    type="number"
                    value={edit.sort_order}
                    onChange={(e) => setEdit({ ...edit, sort_order: Number(e.target.value) })}
                    style={{ ...styles.input, width: 72 }}
                  />
                </td>
                <td style={styles.td}>
                  <button onClick={() => saveEdit(c.id)} disabled={busy === c.id} style={styles.smallPrimary}>
                    Guardar
                  </button>
                  <button onClick={() => setEditingId(null)} style={styles.smallGhost}>
                    Cancelar
                  </button>
                </td>
              </tr>
            ) : (
              <tr key={c.id}>
                <td style={styles.tdMono}>{c.id}</td>
                <td style={styles.td}>{c.label}</td>
                <td style={styles.td}>{(c.terms ?? []).join(", ") || "—"}</td>
                <td className="num">{c.prompt_count ?? 0}</td>
                <td className="num">{c.sort_order ?? 0}</td>
                <td style={styles.td}>
                  <button onClick={() => startEdit(c)} style={styles.smallGhost}>
                    Editar
                  </button>
                  <button
                    onClick={() => handleDelete(c.id)}
                    disabled={busy === c.id}
                    style={styles.smallDanger}
                  >
                    Borrar
                  </button>
                </td>
              </tr>
            ),
          )}
          {!managed.length && (
            <tr>
              <td colSpan={6} style={styles.td}>
                No hay clusters definidos todavía.
              </td>
            </tr>
          )}
        </tbody>
      </table>
</DataTable>
    </section>
  );
}

const styles: Record<string, React.CSSProperties> = {
  card: {
    background: theme.white,
    border: `1px solid ${theme.gray300}`,
    borderRadius: 12,
    padding: 16,
  },
  h2: { marginTop: 0, color: theme.green400, fontSize: 18 },
  help: { color: "#556", fontSize: 13, margin: "4px 0 12px" },
  createRow: { display: "flex", gap: 12, flexWrap: "wrap", alignItems: "flex-end", marginBottom: 16 },
  label: { display: "flex", flexDirection: "column", gap: 4, fontSize: 12, color: "#445" },
  input: { padding: "8px 10px", borderRadius: 8, border: `1px solid ${theme.gray300}`, fontSize: 14, minWidth: 140 },
  primaryBtn: {
    background: theme.green400,
    color: theme.white,
    border: "none",
    borderRadius: 8,
    padding: "10px 16px",
    fontSize: 14,
    fontWeight: 600,
    cursor: "pointer",
  },
  smallPrimary: {
    background: theme.green400,
    color: theme.white,
    border: "none",
    borderRadius: 6,
    padding: "5px 10px",
    fontSize: 12,
    cursor: "pointer",
    marginRight: 6,
  },
  smallGhost: {
    background: "transparent",
    border: `1px solid ${theme.gray300}`,
    borderRadius: 6,
    padding: "5px 10px",
    fontSize: 12,
    cursor: "pointer",
    marginRight: 6,
  },
  smallDanger: {
    background: "transparent",
    color: "#b00020",
    border: "1px solid #e8b4b8",
    borderRadius: 6,
    padding: "5px 10px",
    fontSize: 12,
    cursor: "pointer",
  },
  table: { width: "100%", borderCollapse: "collapse", fontSize: 13 },
  th: { textAlign: "left", padding: "6px 8px", borderBottom: `2px solid ${theme.gray300}`, color: "#445" },
  td: { padding: "6px 8px", borderBottom: `1px solid ${theme.gray100}`, verticalAlign: "top" },
  tdNum: { padding: "6px 8px", borderBottom: `1px solid ${theme.gray100}`, textAlign: "right", fontVariantNumeric: "tabular-nums" },
  tdMono: { padding: "6px 8px", borderBottom: `1px solid ${theme.gray100}`, fontFamily: "monospace", fontSize: 12 },
  error: { color: "#b00020", margin: "0 0 8px" },
  ok: { color: theme.green400, margin: "0 0 8px", fontWeight: 600 },
};
