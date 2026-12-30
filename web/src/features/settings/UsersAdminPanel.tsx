import { useCallback, useEffect, useState } from "react";
import { adminApi, type AuthUser } from "../../shared/api/api";
import { theme } from "../../shared/theme";
import { DataTable } from "../../shared/ui/DataTable";

export function UsersAdminPanel({
  allowedDomains,
  sessionDays,
  onSaveAuthConfig,
  savingAuthConfig,
}: {
  allowedDomains: string;
  sessionDays: string;
  onSaveAuthConfig: (domains: string, days: string) => Promise<void>;
  savingAuthConfig: boolean;
}) {
  const [users, setUsers] = useState<AuthUser[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [message, setMessage] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [domains, setDomains] = useState(allowedDomains);
  const [days, setDays] = useState(sessionDays);

  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [role, setRole] = useState<"admin" | "viewer">("viewer");

  const [editId, setEditId] = useState<string | null>(null);
  const [editEmail, setEditEmail] = useState("");
  const [editPassword, setEditPassword] = useState("");
  const [editRole, setEditRole] = useState<"admin" | "viewer">("viewer");
  const [editActive, setEditActive] = useState(true);

  const load = useCallback(async () => {
    try {
      setError(null);
      const res = await adminApi.listUsers();
      setUsers(res.users);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Error cargando usuarios");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  useEffect(() => {
    setDomains(allowedDomains);
    setDays(sessionDays);
  }, [allowedDomains, sessionDays]);

  async function handleCreate() {
    setMessage(null);
    setError(null);
    try {
      await adminApi.createUser({ email: email.trim(), password, role, active: true });
      setEmail("");
      setPassword("");
      setRole("viewer");
      setMessage("Usuario creado");
      await load();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Error creando usuario");
    }
  }

  function startEdit(u: AuthUser) {
    setEditId(u.user_id);
    setEditEmail(u.email);
    setEditPassword("");
    setEditRole(u.role);
    setEditActive(u.active);
  }

  async function handleUpdate() {
    if (!editId) return;
    setMessage(null);
    setError(null);
    try {
      const body: {
        email?: string;
        password?: string;
        role?: "admin" | "viewer";
        active?: boolean;
      } = {
        email: editEmail.trim(),
        role: editRole,
        active: editActive,
      };
      if (editPassword.trim()) body.password = editPassword.trim();
      await adminApi.updateUser(editId, body);
      setEditId(null);
      setMessage("Usuario actualizado");
      await load();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Error actualizando usuario");
    }
  }

  async function handleDelete(userId: string) {
    if (!window.confirm("¿Eliminar este usuario?")) return;
    setMessage(null);
    setError(null);
    try {
      await adminApi.deleteUser(userId);
      setMessage("Usuario eliminado");
      await load();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Error eliminando usuario");
    }
  }

  return (
    <section style={styles.card}>
      <h2 style={styles.h2}>Usuarios y acceso</h2>
      <p style={styles.help}>
        Solo correos de dominios permitidos. Admin: DataForSEO, prompts, runs y sistema. Viewer: lectura +
        workflow de oportunidades.
      </p>
      {error && <p style={styles.error}>{error}</p>}
      {message && <p style={styles.success}>{message}</p>}

      <div style={styles.formRow}>
        <label style={styles.label}>
          Dominios permitidos
          <input
            style={styles.input}
            value={domains}
            onChange={(e) => setDomains(e.target.value)}
            placeholder="example.com"
          />
        </label>
        <label style={styles.label}>
          Días de sesión
          <input
            style={{ ...styles.input, maxWidth: 100 }}
            value={days}
            onChange={(e) => setDays(e.target.value)}
          />
        </label>
        <button
          type="button"
          style={styles.btn}
          disabled={savingAuthConfig}
          onClick={() => void onSaveAuthConfig(domains, days)}
        >
          Guardar acceso
        </button>
      </div>

      <div style={styles.formRow}>
        <input
          style={styles.input}
          type="email"
          placeholder="email@example.com"
          value={email}
          onChange={(e) => setEmail(e.target.value)}
        />
        <input
          style={styles.input}
          type="password"
          placeholder="contraseña (≥8)"
          value={password}
          onChange={(e) => setPassword(e.target.value)}
          autoComplete="new-password"
        />
        <select
          style={styles.input}
          value={role}
          onChange={(e) => setRole(e.target.value as "admin" | "viewer")}
        >
          <option value="viewer">viewer</option>
          <option value="admin">admin</option>
        </select>
        <button type="button" style={styles.btn} onClick={() => void handleCreate()}>
          Crear usuario
        </button>
      </div>

      {loading ? (
        <p style={styles.help}>Cargando usuarios…</p>
      ) : (
        <DataTable>
<table className="data-table">
          <thead>
            <tr>
              <th style={styles.th}>Email</th>
              <th style={styles.th}>Rol</th>
              <th style={styles.th}>Activo</th>
              <th style={styles.th}>Acciones</th>
            </tr>
          </thead>
          <tbody>
            {users.map((u) => (
              <tr key={u.user_id}>
                {editId === u.user_id ? (
                  <>
                    <td style={styles.td}>
                      <input
                        style={styles.input}
                        value={editEmail}
                        onChange={(e) => setEditEmail(e.target.value)}
                      />
                      <input
                        style={{ ...styles.input, marginTop: 6 }}
                        type="password"
                        placeholder="Nueva contraseña (opcional)"
                        value={editPassword}
                        onChange={(e) => setEditPassword(e.target.value)}
                        autoComplete="new-password"
                      />
                    </td>
                    <td style={styles.td}>
                      <select
                        style={styles.input}
                        value={editRole}
                        onChange={(e) => setEditRole(e.target.value as "admin" | "viewer")}
                      >
                        <option value="viewer">viewer</option>
                        <option value="admin">admin</option>
                      </select>
                    </td>
                    <td style={styles.td}>
                      <label>
                        <input
                          type="checkbox"
                          checked={editActive}
                          onChange={(e) => setEditActive(e.target.checked)}
                        />{" "}
                        activo
                      </label>
                    </td>
                    <td style={styles.td}>
                      <button type="button" style={styles.btn} onClick={() => void handleUpdate()}>
                        Guardar
                      </button>{" "}
                      <button type="button" style={styles.btnGhost} onClick={() => setEditId(null)}>
                        Cancelar
                      </button>
                    </td>
                  </>
                ) : (
                  <>
                    <td style={styles.td}>{u.email}</td>
                    <td style={styles.td}>{u.role}</td>
                    <td style={styles.td}>{u.active ? "sí" : "no"}</td>
                    <td style={styles.td}>
                      <button type="button" style={styles.btnGhost} onClick={() => startEdit(u)}>
                        Editar
                      </button>{" "}
                      <button type="button" style={styles.btnGhost} onClick={() => void handleDelete(u.user_id)}>
                        Eliminar
                      </button>
                    </td>
                  </>
                )}
              </tr>
            ))}
          </tbody>
        </table>
</DataTable>
      )}
    </section>
  );
}

const styles: Record<string, React.CSSProperties> = {
  card: {
    background: theme.white,
    border: `1px solid ${theme.gray300}`,
    borderRadius: 12,
    padding: 16,
    display: "grid",
    gap: 12,
  },
  h2: { margin: 0, fontSize: 18, color: theme.green400 },
  help: { margin: 0, fontSize: 13, opacity: 0.75 },
  formRow: { display: "flex", flexWrap: "wrap", gap: 8, alignItems: "end" },
  label: { display: "grid", gap: 4, fontSize: 12, fontWeight: 600, flex: 1, minWidth: 160 },
  input: {
    padding: "8px 10px",
    borderRadius: 8,
    border: `1px solid ${theme.gray300}`,
    fontSize: 14,
    fontFamily: theme.font,
    minWidth: 140,
  },
  btn: {
    border: "none",
    borderRadius: 8,
    padding: "8px 14px",
    background: theme.green400,
    color: theme.white,
    cursor: "pointer",
    fontFamily: theme.font,
    fontWeight: 600,
  },
  btnGhost: {
    border: `1px solid ${theme.gray300}`,
    borderRadius: 8,
    padding: "6px 10px",
    background: theme.white,
    cursor: "pointer",
    fontFamily: theme.font,
  },
  table: { width: "100%", borderCollapse: "collapse", fontSize: 13 },
  th: { textAlign: "left", padding: "6px 8px", borderBottom: `2px solid ${theme.gray300}` },
  td: { padding: "8px", borderBottom: `1px solid ${theme.gray100}`, verticalAlign: "top" },
  error: { margin: 0, color: "#b00020" },
  success: { margin: 0, color: theme.green400, fontWeight: 600 },
};
