import { useState } from "react";
import { api } from "../../shared/api/api";
import { theme } from "../../shared/theme";

type Props = {
  onCreated: () => void;
};

export function CompetitorAddForm({ onCreated }: Props) {
  const [domain, setDomain] = useState("");
  const [name, setName] = useState("");
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    if (!domain.trim()) return;
    try {
      setBusy(true);
      setError(null);
      setMessage(null);
      const res = await api.createCompetitor({
        domain: domain.trim(),
        name: name.trim() || undefined,
        status: "tracked",
      });
      setMessage(`Añadido: ${res.competitor.domain}`);
      setDomain("");
      setName("");
      onCreated();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Error al añadir");
    } finally {
      setBusy(false);
    }
  }

  return (
    <section style={styles.panel}>
      <h2 style={styles.heading}>Añadir competidor</h2>
      <form onSubmit={(e) => void submit(e)} style={styles.form}>
        <label style={styles.label}>
          Dominio
          <input
            style={styles.input}
            value={domain}
            onChange={(e) => setDomain(e.target.value)}
            placeholder="ejemplo.com"
            required
          />
        </label>
        <label style={styles.label}>
          Nombre (opcional)
          <input
            style={styles.input}
            value={name}
            onChange={(e) => setName(e.target.value)}
            placeholder="Nombre comercial"
          />
        </label>
        <button type="submit" style={styles.btn} disabled={busy || !domain.trim()}>
          {busy ? "Guardando…" : "Trackear"}
        </button>
      </form>
      {message && <p style={styles.ok}>{message}</p>}
      {error && <p style={styles.error}>{error}</p>}
    </section>
  );
}

const styles: Record<string, React.CSSProperties> = {
  panel: {
    background: theme.white,
    border: `1px solid ${theme.gray300}`,
    borderRadius: 12,
    padding: 16,
  },
  heading: { margin: "0 0 12px", color: theme.green400, fontSize: 16 },
  form: { display: "flex", flexWrap: "wrap", gap: 12, alignItems: "flex-end" },
  label: { display: "grid", gap: 4, fontSize: 13, flex: "1 1 180px" },
  input: {
    padding: "8px 10px",
    borderRadius: 8,
    border: `1px solid ${theme.gray300}`,
    fontFamily: theme.font,
  },
  btn: {
    border: "none",
    background: theme.lime300,
    color: theme.black,
    borderRadius: 8,
    padding: "10px 16px",
    cursor: "pointer",
    fontWeight: 600,
    fontFamily: theme.font,
  },
  ok: { margin: "8px 0 0", color: theme.green400, fontSize: 13 },
  error: { margin: "8px 0 0", color: "#b00020", fontSize: 13 },
};
