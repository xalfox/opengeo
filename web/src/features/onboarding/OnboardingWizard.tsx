import { FormEvent, useCallback, useEffect, useState } from "react";
import { Navigate } from "react-router-dom";
import {
  adminApi,
  api,
  authApi,
  type Competitor,
  type SetupStatus,
} from "../../shared/api/api";
import { useAuth } from "../../shared/auth/AuthContext";
import { findMarketPreset, MARKET_PRESETS } from "../../shared/marketPresets";
import { theme } from "../../shared/theme";
import { Button } from "../../shared/ui/Button";

type StepId = "credentials" | "brand" | "market" | "competitors" | "dfs";

const STEPS: { id: StepId; title: string; body: string }[] = [
  {
    id: "credentials",
    title: "1. Credenciales",
    body: "Si el administrador se creó desde variables de entorno, cambia email y contraseña.",
  },
  {
    id: "brand",
    title: "2. Marca",
    body: "Nombre y dominio propio para citas y SoV.",
  },
  {
    id: "market",
    title: "3. Mercado",
    body: "Confirma el mercado base (país e idioma).",
  },
  {
    id: "competitors",
    title: "4. Competidores",
    body: "Añade al menos un dominio a seguir.",
  },
  {
    id: "dfs",
    title: "5. DataForSEO",
    body: "Conecta la cuenta de medición.",
  },
];

function firstIncomplete(status: SetupStatus | null): StepId {
  if (!status) return "credentials";
  for (const step of STEPS) {
    if (!status.steps[step.id]) return step.id;
  }
  return "dfs";
}

export function OnboardingWizard({ onComplete }: { onComplete?: () => void }) {
  const { user, isAdmin, refresh, logout } = useAuth();
  const [status, setStatus] = useState<SetupStatus | null>(null);
  const [step, setStep] = useState<StepId>("credentials");
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [message, setMessage] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    const next = await adminApi.setupStatus();
    setStatus(next);
    setStep(firstIncomplete(next));
    return next;
  }, []);

  useEffect(() => {
    void load()
      .catch((err) => setError(err instanceof Error ? err.message : "No se pudo cargar el setup"))
      .finally(() => setLoading(false));
  }, [load]);

  useEffect(() => {
    if (status?.complete) onComplete?.();
  }, [status?.complete, onComplete]);

  if (!isAdmin) {
    return (
      <div style={styles.page}>
        <div style={styles.card}>
          <h1 style={styles.title}>Configuración pendiente</h1>
          <p style={styles.sub}>
            Un administrador debe completar el onboarding antes de usar el dashboard.
          </p>
          <Button variant="secondary" onClick={() => void logout()}>
            Cerrar sesión
          </Button>
        </div>
      </div>
    );
  }

  if (loading) {
    return (
      <div style={styles.page}>
        <p style={{ color: theme.black }}>Cargando onboarding…</p>
      </div>
    );
  }

  if (status?.complete) {
    return <Navigate to="/today" replace />;
  }

  const stepIndex = STEPS.findIndex((s) => s.id === step);

  return (
    <div style={styles.page}>
      <div style={styles.shell}>
        <header style={styles.header}>
          <p style={styles.kicker}>OpenGeo · Primera configuración</p>
          <h1 style={styles.title}>Onboarding</h1>
          <p style={styles.sub}>Solo lo necesario para medir. Lo demás queda en Sistema.</p>
          <div style={styles.stepper}>
            {STEPS.map((item) => {
              const done = Boolean(status?.steps[item.id]);
              const on = item.id === step;
              return (
                <div
                  key={item.id}
                  style={{
                    ...styles.stepCard,
                    borderColor: on ? theme.green400 : theme.gray300,
                    background: on ? "#e7f2ee" : done ? "#f0f7f4" : theme.gray100,
                  }}
                >
                  <strong style={{ fontSize: 13, color: theme.green400 }}>{item.title}</strong>
                  <p style={{ margin: "4px 0 0", fontSize: 12, color: "#445" }}>{item.body}</p>
                </div>
              );
            })}
          </div>
        </header>

        <section style={styles.card}>
          {error && <p style={styles.error}>{error}</p>}
          {message && <p style={styles.ok}>{message}</p>}

          {step === "credentials" && (
            <CredentialsStep
              email={user?.email || ""}
              busy={busy}
              setBusy={setBusy}
              setError={setError}
              onSaved={async () => {
                await refresh();
                const next = await load();
                setMessage("Credenciales actualizadas.");
                if (!next.complete) setStep(firstIncomplete(next));
              }}
            />
          )}

          {step === "brand" && (
            <BrandStep
              initial={status?.brand}
              busy={busy}
              onBack={() => setStep("credentials")}
              onSubmit={async (payload) => {
                setBusy(true);
                setError(null);
                setMessage(null);
                try {
                  await adminApi.patchBrand(payload);
                  const next = await load();
                  setMessage("Marca guardada.");
                  if (!next.complete) setStep(firstIncomplete(next));
                } catch (err) {
                  setError(err instanceof Error ? err.message : "No se pudo guardar la marca");
                } finally {
                  setBusy(false);
                }
              }}
            />
          )}

          {step === "market" && (
            <MarketStep
              initial={status?.market}
              busy={busy}
              onBack={() => setStep("brand")}
              onSubmit={async (payload) => {
                setBusy(true);
                setError(null);
                setMessage(null);
                try {
                  await adminApi.confirmBaseMarket(payload);
                  const next = await load();
                  setMessage("Mercado base confirmado.");
                  if (!next.complete) setStep(firstIncomplete(next));
                } catch (err) {
                  setError(err instanceof Error ? err.message : "No se pudo confirmar el mercado");
                } finally {
                  setBusy(false);
                }
              }}
            />
          )}

          {step === "competitors" && (
            <CompetitorsStep
              tracked={status?.competitors_tracked || 0}
              busy={busy}
              onBack={() => setStep("market")}
              onAdded={async () => {
                const next = await load();
                setMessage("Competidor añadido.");
                if (next.steps.competitors) setStep(firstIncomplete(next));
              }}
              onContinue={async () => {
                const next = await load();
                if (!next.steps.competitors) {
                  setError("Añade al menos un competidor tracked.");
                  return;
                }
                setStep(firstIncomplete(next));
              }}
              setBusy={setBusy}
              setError={setError}
            />
          )}

          {step === "dfs" && (
            <DfsStep
              busy={busy}
              onBack={() => setStep("competitors")}
              onSubmit={async (payload) => {
                setBusy(true);
                setError(null);
                setMessage(null);
                try {
                  const probe = await adminApi.testDfs(payload);
                  if (!probe.ok) {
                    throw new Error(probe.error || "Credenciales DataForSEO inválidas");
                  }
                  await adminApi.updateDfsCredentials(payload);
                  const next = await load();
                  setMessage("DataForSEO conectado.");
                  if (next.complete) {
                    // Navigate via status.complete above on next render
                    setStatus(next);
                  }
                } catch (err) {
                  setError(err instanceof Error ? err.message : "No se pudo conectar DataForSEO");
                } finally {
                  setBusy(false);
                }
              }}
            />
          )}

          <p style={styles.footerHint}>
            Paso {stepIndex + 1} de {STEPS.length} · {user?.email}
          </p>
        </section>
      </div>
    </div>
  );
}

function CredentialsStep({
  email,
  busy,
  setBusy,
  setError,
  onSaved,
}: {
  email: string;
  busy: boolean;
  setBusy: (v: boolean) => void;
  setError: (v: string | null) => void;
  onSaved: () => Promise<void>;
}) {
  const [currentPassword, setCurrentPassword] = useState("");
  const [newEmail, setNewEmail] = useState(email);
  const [password, setPassword] = useState("");
  const [confirm, setConfirm] = useState("");
  const [recoveryCode, setRecoveryCode] = useState<string | null>(null);
  const [savedEmail, setSavedEmail] = useState<string | null>(null);
  const [ackRecovery, setAckRecovery] = useState(false);

  useEffect(() => {
    setNewEmail(email);
  }, [email]);

  return (
    <form
      style={styles.form}
      onSubmit={(e) => {
        e.preventDefault();
        if (recoveryCode) {
          if (!ackRecovery) return;
          void (async () => {
            setBusy(true);
            setError(null);
            try {
              await authApi.acknowledgeRecoveryCode();
              await onSaved();
            } catch (err) {
              setError(err instanceof Error ? err.message : "No se pudo continuar");
            } finally {
              setBusy(false);
            }
          })();
          return;
        }
        if (password !== confirm) return;
        void (async () => {
          setBusy(true);
          setError(null);
          try {
            const res = await authApi.changeCredentials({
              current_password: currentPassword,
              email: newEmail.trim(),
              password,
            });
            if (!res.user?.email) {
              throw new Error("La base de datos no devolvió el email guardado");
            }
            setSavedEmail(res.user.email);
            setRecoveryCode(res.recovery_code || null);
            setAckRecovery(false);
            if (!res.recovery_code) {
              await onSaved();
            }
          } catch (err) {
            setError(err instanceof Error ? err.message : "No se pudieron guardar");
          } finally {
            setBusy(false);
          }
        })();
      }}
    >
      <h2 style={styles.sectionTitle}>Cambia las credenciales</h2>
      {!recoveryCode ? (
        <>
          <p style={styles.sub}>
            Se escriben en base de datos al confirmar. Después verás un código de recuperación
            (sin email). Guárdalo: no se vuelve a mostrar.
          </p>
          <label style={styles.label}>
            Contraseña actual
            <input
              style={styles.input}
              type="password"
              value={currentPassword}
              onChange={(e) => setCurrentPassword(e.target.value)}
              required
            />
          </label>
          <label style={styles.label}>
            Email nuevo
            <input
              style={styles.input}
              type="email"
              value={newEmail}
              onChange={(e) => setNewEmail(e.target.value)}
              required
            />
          </label>
          <label style={styles.label}>
            Contraseña nueva
            <input
              style={styles.input}
              type="password"
              minLength={8}
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              required
            />
          </label>
          <label style={styles.label}>
            Confirmar contraseña
            <input
              style={styles.input}
              type="password"
              minLength={8}
              value={confirm}
              onChange={(e) => setConfirm(e.target.value)}
              required
            />
          </label>
          {password && confirm && password !== confirm && (
            <p style={styles.error}>Las contraseñas no coinciden</p>
          )}
        </>
      ) : (
        <>
          <p style={styles.ok}>
            Guardado en base de datos: <strong>{savedEmail}</strong>
          </p>
          <p style={styles.sub}>
            Copia y guarda este código. Si pierdes el login, úsalo en «Recuperar acceso (beta)».
          </p>
          <div style={styles.recoveryBox}>
            <code style={styles.recoveryCode}>{recoveryCode}</code>
          </div>
          <label style={{ display: "flex", gap: 8, alignItems: "center", fontSize: 14 }}>
            <input
              type="checkbox"
              checked={ackRecovery}
              onChange={(e) => setAckRecovery(e.target.checked)}
            />
            He guardado el código de recuperación
          </label>
        </>
      )}
      <Button
        variant="primary"
        type="submit"
        disabled={
          busy ||
          (!recoveryCode && (!password || password !== confirm)) ||
          (Boolean(recoveryCode) && !ackRecovery)
        }
      >
        {busy ? "Guardando…" : recoveryCode ? "Continuar" : "Guardar en base de datos"}
      </Button>
    </form>
  );
}

function BrandStep({
  initial,
  busy,
  onBack,
  onSubmit,
}: {
  initial?: SetupStatus["brand"];
  busy: boolean;
  onBack: () => void;
  onSubmit: (body: { name: string; domain: string; brand_id?: string }) => Promise<void>;
}) {
  const [name, setName] = useState(initial?.name && initial.name !== "Acme" ? initial.name : "");
  const [domain, setDomain] = useState(
    initial?.domain && initial.domain !== "acme.example" ? initial.domain : "",
  );
  const [brandId, setBrandId] = useState(
    initial?.brand_id && initial.brand_id !== "acme" ? initial.brand_id : "",
  );

  return (
    <form
      style={styles.form}
      onSubmit={(e) => {
        e.preventDefault();
        void onSubmit({
          name: name.trim(),
          domain: domain.trim(),
          brand_id: brandId.trim() || undefined,
        });
      }}
    >
      <h2 style={styles.sectionTitle}>Marca y dominio</h2>
      <label style={styles.label}>
        Nombre
        <input
          style={styles.input}
          value={name}
          onChange={(e) => setName(e.target.value)}
          placeholder="Acme"
          required
          minLength={2}
        />
      </label>
      <label style={styles.label}>
        Dominio
        <input
          style={styles.input}
          value={domain}
          onChange={(e) => setDomain(e.target.value)}
          placeholder="acme.com"
          required
        />
      </label>
      <label style={styles.label}>
        Brand id (opcional)
        <input
          style={styles.input}
          value={brandId}
          onChange={(e) => setBrandId(e.target.value)}
          placeholder="acme"
          pattern="[a-z][a-z0-9_-]{1,31}"
        />
      </label>
      <div style={styles.row}>
        <Button variant="secondary" type="button" onClick={onBack} disabled={busy}>
          Atrás
        </Button>
        <Button variant="primary" type="submit" disabled={busy}>
          {busy ? "Guardando…" : "Guardar y continuar"}
        </Button>
      </div>
    </form>
  );
}

function MarketStep({
  initial,
  busy,
  onBack,
  onSubmit,
}: {
  initial?: SetupStatus["market"];
  busy: boolean;
  onBack: () => void;
  onSubmit: (body: {
    label: string;
    country_iso: string;
    language_code: string;
    language_name: string;
    location_name: string;
    location_code?: number;
  }) => Promise<void>;
}) {
  const seed = findMarketPreset(initial?.country_iso) || MARKET_PRESETS[0];
  const [countryIso, setCountryIso] = useState(seed.country_iso);
  const [label, setLabel] = useState(initial?.label || seed.label);
  const [languageCode, setLanguageCode] = useState(initial?.language_code || seed.language_code);
  const [languageName, setLanguageName] = useState(initial?.language_name || seed.language_name);
  const [locationName, setLocationName] = useState(initial?.location_name || seed.location_name);
  const [locationCode, setLocationCode] = useState(
    Number(initial?.location_code || seed.location_code),
  );
  const [showAdvanced, setShowAdvanced] = useState(false);

  function applyCountry(iso: string) {
    const preset = findMarketPreset(iso);
    if (!preset) return;
    setCountryIso(preset.country_iso);
    setLabel(preset.label);
    setLanguageCode(preset.language_code);
    setLanguageName(preset.language_name);
    setLocationName(preset.location_name);
    setLocationCode(preset.location_code);
  }

  return (
    <form
      style={styles.form}
      onSubmit={(e) => {
        e.preventDefault();
        void onSubmit({
          label: label.trim(),
          country_iso: countryIso.trim(),
          language_code: languageCode.trim(),
          language_name: languageName.trim(),
          location_name: locationName.trim(),
          location_code: locationCode || undefined,
        });
      }}
    >
      <h2 style={styles.sectionTitle}>Mercado base</h2>
      <p style={styles.sub}>
        Elige el país. Idioma y location DataForSEO se rellenan solos; el código queda oculto.
      </p>
      <label style={styles.label}>
        País
        <select
          style={styles.input}
          value={countryIso}
          onChange={(e) => applyCountry(e.target.value)}
          required
        >
          {MARKET_PRESETS.map((preset) => (
            <option key={preset.country_iso} value={preset.country_iso}>
              {preset.label} ({preset.country_iso})
            </option>
          ))}
        </select>
      </label>
      <label style={styles.label}>
        Nombre del mercado
        <input style={styles.input} value={label} onChange={(e) => setLabel(e.target.value)} required />
      </label>
      <p style={{ ...styles.sub, margin: 0 }}>
        Idioma: {languageName} ({languageCode}) · Location: {locationName}
      </p>
      <button
        type="button"
        style={styles.linkBtn}
        onClick={() => setShowAdvanced((v) => !v)}
      >
        {showAdvanced ? "Ocultar detalles técnicos" : "Mostrar detalles técnicos"}
      </button>
      {showAdvanced && (
        <>
          <label style={styles.label}>
            Código idioma
            <input
              style={styles.input}
              value={languageCode}
              onChange={(e) => setLanguageCode(e.target.value)}
              required
            />
          </label>
          <label style={styles.label}>
            Nombre del idioma
            <input
              style={styles.input}
              value={languageName}
              onChange={(e) => setLanguageName(e.target.value)}
              required
            />
          </label>
          <label style={styles.label}>
            Location DataForSEO
            <input
              style={styles.input}
              value={locationName}
              onChange={(e) => setLocationName(e.target.value)}
              required
            />
          </label>
          <label style={styles.label}>
            Location code
            <input
              style={styles.input}
              type="number"
              value={locationCode}
              onChange={(e) => setLocationCode(Number(e.target.value) || 0)}
              required
            />
          </label>
        </>
      )}
      <div style={styles.row}>
        <Button variant="secondary" type="button" onClick={onBack} disabled={busy}>
          Atrás
        </Button>
        <Button variant="primary" type="submit" disabled={busy || !locationCode}>
          {busy ? "Guardando…" : "Confirmar y continuar"}
        </Button>
      </div>
    </form>
  );
}

function CompetitorsStep({
  tracked,
  busy,
  onBack,
  onAdded,
  onContinue,
  setBusy,
  setError,
}: {
  tracked: number;
  busy: boolean;
  onBack: () => void;
  onAdded: () => Promise<void>;
  onContinue: () => Promise<void>;
  setBusy: (v: boolean) => void;
  setError: (v: string | null) => void;
}) {
  const [domain, setDomain] = useState("");
  const [name, setName] = useState("");
  const [items, setItems] = useState<Competitor[]>([]);

  useEffect(() => {
    void api
      .competitors("tracked")
      .then((list) => setItems(Array.isArray(list) ? list : []))
      .catch(() => setItems([]));
  }, [tracked]);

  async function addCompetitor(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await api.createCompetitor({
        domain: domain.trim(),
        name: name.trim() || undefined,
        status: "tracked",
      });
      setDomain("");
      setName("");
      await onAdded();
    } catch (err) {
      setError(err instanceof Error ? err.message : "No se pudo añadir");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div style={styles.form}>
      <h2 style={styles.sectionTitle}>Competidores</h2>
      <p style={styles.sub}>Añade al menos un dominio tracked. El discovery avanzado queda en la pestaña Competidores.</p>
      <ul style={styles.list}>
        {items.map((item) => (
          <li key={item.domain}>
            <strong>{item.domain}</strong>
            {item.name ? ` · ${item.name}` : ""}
          </li>
        ))}
        {!items.length && <li style={{ opacity: 0.6 }}>Todavía no hay competidores</li>}
      </ul>
      <form style={{ display: "grid", gap: 10 }} onSubmit={(e) => void addCompetitor(e)}>
        <label style={styles.label}>
          Dominio
          <input
            style={styles.input}
            value={domain}
            onChange={(e) => setDomain(e.target.value)}
            placeholder="rival.com"
            required
            minLength={3}
          />
        </label>
        <label style={styles.label}>
          Nombre (opcional)
          <input style={styles.input} value={name} onChange={(e) => setName(e.target.value)} />
        </label>
        <Button variant="secondary" type="submit" disabled={busy || domain.trim().length < 3}>
          {busy ? "Añadiendo…" : "Añadir competidor"}
        </Button>
      </form>
      <div style={styles.row}>
        <Button variant="secondary" type="button" onClick={onBack} disabled={busy}>
          Atrás
        </Button>
        <Button
          variant="primary"
          type="button"
          disabled={busy || tracked < 1}
          onClick={() => void onContinue()}
        >
          Continuar
        </Button>
      </div>
    </div>
  );
}

function DfsStep({
  busy,
  onBack,
  onSubmit,
}: {
  busy: boolean;
  onBack: () => void;
  onSubmit: (body: { login: string; password: string }) => Promise<void>;
}) {
  const [email, setEmail] = useState("");
  const [apiPassword, setApiPassword] = useState("");

  return (
    <form
      style={styles.form}
      onSubmit={(e) => {
        e.preventDefault();
        void onSubmit({ login: email.trim(), password: apiPassword });
      }}
    >
      <h2 style={styles.sectionTitle}>DataForSEO</h2>
      <p style={styles.sub}>
        Email y API password de{" "}
        <a href="https://app.dataforseo.com/api-access" target="_blank" rel="noreferrer">
          app.dataforseo.com/api-access
        </a>
        . No uses la contraseña de la cuenta.
      </p>
      <label style={styles.label}>
        Email
        <input
          style={styles.input}
          type="email"
          value={email}
          onChange={(e) => setEmail(e.target.value)}
          placeholder="tu@empresa.com"
          autoComplete="off"
          required
        />
      </label>
      <label style={styles.label}>
        API password
        <input
          style={styles.input}
          type="password"
          value={apiPassword}
          onChange={(e) => setApiPassword(e.target.value)}
          placeholder="API password"
          autoComplete="new-password"
          required
        />
      </label>
      <div style={styles.row}>
        <Button variant="secondary" type="button" onClick={onBack} disabled={busy}>
          Atrás
        </Button>
        <Button variant="primary" type="submit" disabled={busy}>
          {busy ? "Comprobando…" : "Probar y guardar"}
        </Button>
      </div>
    </form>
  );
}

const styles: Record<string, React.CSSProperties> = {
  page: {
    minHeight: "100vh",
    padding: 24,
    background: theme.gray100,
    fontFamily: theme.font,
    color: theme.black,
    boxSizing: "border-box",
  },
  shell: {
    width: "min(920px, 100%)",
    margin: "0 auto",
    display: "grid",
    gap: 16,
  },
  header: { color: theme.black },
  kicker: {
    margin: 0,
    textTransform: "uppercase",
    letterSpacing: "0.06em",
    fontSize: theme.type.kicker,
    opacity: 0.85,
  },
  title: { margin: "6px 0", fontSize: 28, fontWeight: 600 },
  sectionTitle: { margin: 0, fontSize: theme.type.pageTitle, color: theme.green400 },
  sub: { margin: 0, fontSize: theme.type.body, opacity: 0.8 },
  stepper: {
    display: "grid",
    gridTemplateColumns: "repeat(auto-fit, minmax(140px, 1fr))",
    gap: 8,
    marginTop: 16,
  },
  stepCard: {
    padding: "8px 10px",
    borderRadius: 8,
    border: "1px solid",
    color: theme.black,
  },
  card: {
    background: theme.white,
    borderRadius: 16,
    padding: 24,
    border: `1px solid ${theme.gray300}`,
    boxShadow: "0 18px 40px rgba(3,48,40,0.12)",
  },
  form: { display: "grid", gap: 12 },
  label: { display: "grid", gap: 6, fontSize: theme.type.kicker, fontWeight: 600 },
  input: {
    height: theme.controlHeight,
    padding: "0 12px",
    borderRadius: theme.radius.sm,
    border: `1px solid ${theme.gray300}`,
    fontSize: theme.type.body,
    fontFamily: theme.font,
    boxSizing: "border-box",
  },
  row: { display: "flex", gap: 10, flexWrap: "wrap" },
  list: { margin: 0, paddingLeft: 18, fontSize: 14 },
  linkBtn: {
    border: "none",
    background: "transparent",
    color: theme.green400,
    textAlign: "left",
    padding: 0,
    cursor: "pointer",
    fontSize: 13,
    fontFamily: theme.font,
    textDecoration: "underline",
  },
  recoveryBox: {
    background: theme.gray100,
    border: `1px dashed ${theme.gray300}`,
    borderRadius: 8,
    padding: "14px 16px",
    textAlign: "center",
  },
  recoveryCode: {
    fontSize: 20,
    letterSpacing: "0.08em",
    fontWeight: 700,
    color: theme.green400,
  },
  error: { margin: 0, color: theme.danger, fontSize: theme.type.body },
  ok: { margin: 0, color: theme.success, fontSize: theme.type.body },
  footerHint: { margin: "16px 0 0", fontSize: 12, opacity: 0.6 },
};
