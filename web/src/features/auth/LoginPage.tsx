import { FormEvent, useEffect, useState } from "react";
import { authApi } from "../../shared/api/api";
import { useAuth } from "../../shared/auth/AuthContext";
import { getLocale, setLocale, t, type Locale } from "../../shared/i18n";
import { theme } from "../../shared/theme";
import { Button } from "../../shared/ui/Button";
import { Logo } from "../../shared/ui/Logo";

export function LoginPage() {
  const { login, refresh } = useAuth();
  const [locale, setLocaleState] = useState<Locale>(getLocale());
  const [mode, setMode] = useState<"login" | "setup" | "recovery">("login");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [confirm, setConfirm] = useState("");
  const [installToken, setInstallToken] = useState("");
  const [recoveryAvailable, setRecoveryAvailable] = useState(false);
  const [demoMode, setDemoMode] = useState(false);
  const [recoveryCode, setRecoveryCode] = useState("");
  const [recoveryEmail, setRecoveryEmail] = useState("");
  const [recoveryPassword, setRecoveryPassword] = useState("");
  const [recoveryConfirm, setRecoveryConfirm] = useState("");
  const [issuedRecovery, setIssuedRecovery] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [message, setMessage] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);

  useEffect(() => {
    void authApi
      .loginHints()
      .then((hints) => {
        setRecoveryAvailable(Boolean(hints.recovery_available));
        setDemoMode(Boolean(hints.demo_mode));
        if (hints.needs_setup) setMode("setup");
      })
      .catch(() => {
        setRecoveryAvailable(true);
      });
  }, []);

  function switchLocale(next: Locale) {
    setLocale(next);
    setLocaleState(next);
  }

  async function onSubmit(e: FormEvent) {
    e.preventDefault();
    setSubmitting(true);
    setError(null);
    setMessage(null);
    try {
      await login(email.trim(), password);
    } catch (err) {
      setError(err instanceof Error ? err.message : "No se pudo iniciar sesión");
    } finally {
      setSubmitting(false);
    }
  }

  async function onSetup(e: FormEvent) {
    e.preventDefault();
    if (password !== confirm) return;
    setSubmitting(true);
    setError(null);
    try {
      if (issuedRecovery) {
        await authApi.acknowledgeRecoveryCode();
        await refresh();
        return;
      }
      const res = await authApi.setupAdmin({
        email: email.trim(),
        password,
        install_token: installToken.trim(),
      });
      if (res.recovery_code) {
        setIssuedRecovery(res.recovery_code);
        setMessage(t("saveRecovery", locale));
      } else {
        await refresh();
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "No se pudo crear el administrador");
    } finally {
      setSubmitting(false);
    }
  }

  async function onRecover(e: FormEvent) {
    e.preventDefault();
    if (recoveryPassword !== recoveryConfirm) return;
    setSubmitting(true);
    setError(null);
    setMessage(null);
    try {
      if (issuedRecovery) {
        await authApi.acknowledgeRecoveryCode();
        await refresh();
        return;
      }
      const res = await authApi.recoverAccess({
        recovery_code: recoveryCode.trim(),
        email: recoveryEmail.trim(),
        password: recoveryPassword,
      });
      if (res.recovery_code) {
        setIssuedRecovery(res.recovery_code);
        setMessage(t("saveRecovery", locale));
      } else {
        await refresh();
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "No se pudo recuperar el acceso");
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <div style={styles.page}>
      {mode === "setup" ? (
        <form style={styles.card} onSubmit={(e) => void onSetup(e)}>
          <LocaleSwitch locale={locale} onChange={switchLocale} />
          <Logo />
          {demoMode ? <p style={styles.demo}>Demostración · datos sintéticos, no mediciones reales</p> : null}
          <h1 style={styles.title}>{t("setupTitle", locale)}</h1>
          <p style={styles.sub}>{t("setupSub", locale)}</p>
          {!issuedRecovery ? (
            <>
              <label style={styles.label}>
                {t("installToken", locale)}
                <input
                  style={styles.input}
                  value={installToken}
                  onChange={(e) => setInstallToken(e.target.value)}
                  autoComplete="off"
                  required
                />
              </label>
              <label style={styles.label}>
                {t("email", locale)}
                <input
                  style={styles.input}
                  type="email"
                  autoComplete="username"
                  value={email}
                  onChange={(e) => setEmail(e.target.value)}
                  required
                />
              </label>
              <label style={styles.label}>
                {t("password", locale)}
                <input
                  style={styles.input}
                  type="password"
                  autoComplete="new-password"
                  minLength={10}
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                  required
                />
              </label>
              <label style={styles.label}>
                {t("confirmPassword", locale)}
                <input
                  style={styles.input}
                  type="password"
                  autoComplete="new-password"
                  minLength={10}
                  value={confirm}
                  onChange={(e) => setConfirm(e.target.value)}
                  required
                />
              </label>
            </>
          ) : (
            <div style={styles.callout}>
              <p style={styles.hint}>{t("saveRecovery", locale)}</p>
              <p style={styles.hint}>
                <code>{issuedRecovery}</code>
              </p>
            </div>
          )}
          {password && confirm && password !== confirm && (
            <p style={styles.error}>Las contraseñas no coinciden</p>
          )}
          {error && <p style={styles.error}>{error}</p>}
          {message && <p style={styles.ok}>{message}</p>}
          <Button
            variant="primary"
            className="btn-block"
            type="submit"
            disabled={submitting || (!issuedRecovery && password !== confirm)}
          >
            {issuedRecovery ? t("continue", locale) : t("createAdmin", locale)}
          </Button>
        </form>
      ) : mode === "login" ? (
        <form style={styles.card} onSubmit={onSubmit}>
          <LocaleSwitch locale={locale} onChange={switchLocale} />
          <Logo />
          {demoMode ? <p style={styles.demo}>Demostración · datos sintéticos, no mediciones reales</p> : null}
          <h1 style={styles.title}>{t("loginTitle", locale)}</h1>
          <p style={styles.sub}>{t("loginSub", locale)}</p>
          <label style={styles.label}>
            {t("email", locale)}
            <input
              style={styles.input}
              type="email"
              autoComplete="username"
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              required
            />
          </label>
          <label style={styles.label}>
            {t("password", locale)}
            <input
              style={styles.input}
              type="password"
              autoComplete="current-password"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              required
            />
          </label>
          {error && <p style={styles.error}>{error}</p>}
          <Button variant="primary" className="btn-block" type="submit" disabled={submitting}>
            {submitting ? t("signingIn", locale) : t("signIn", locale)}
          </Button>
          {recoveryAvailable && (
            <button type="button" style={styles.linkBtn} onClick={() => setMode("recovery")}>
              {t("recover", locale)}
            </button>
          )}
        </form>
      ) : (
        <form style={styles.card} onSubmit={(e) => void onRecover(e)}>
          <LocaleSwitch locale={locale} onChange={switchLocale} />
          <p style={styles.kicker}>{t("product", locale)}</p>
          <h1 style={styles.title}>{t("recoverTitle", locale)}</h1>
          <p style={styles.sub}>{t("recoverSub", locale)}</p>
          <label style={styles.label}>
            {t("recoveryCode", locale)}
            <input
              style={styles.input}
              value={recoveryCode}
              onChange={(e) => setRecoveryCode(e.target.value)}
              placeholder="OG-…"
              required
            />
          </label>
          <label style={styles.label}>
            {t("email", locale)}
            <input
              style={styles.input}
              type="email"
              value={recoveryEmail}
              onChange={(e) => setRecoveryEmail(e.target.value)}
              required
            />
          </label>
          <label style={styles.label}>
            {t("password", locale)}
            <input
              style={styles.input}
              type="password"
              minLength={8}
              value={recoveryPassword}
              onChange={(e) => setRecoveryPassword(e.target.value)}
              required
            />
          </label>
          <label style={styles.label}>
            {t("confirmPassword", locale)}
            <input
              style={styles.input}
              type="password"
              minLength={8}
              value={recoveryConfirm}
              onChange={(e) => setRecoveryConfirm(e.target.value)}
              required
            />
          </label>
          {recoveryPassword && recoveryConfirm && recoveryPassword !== recoveryConfirm && (
            <p style={styles.error}>Las contraseñas no coinciden</p>
          )}
          {issuedRecovery && (
            <div style={styles.callout}>
              <p style={styles.hint}>
                {t("saveRecovery", locale)} <code>{issuedRecovery}</code>
              </p>
            </div>
          )}
          {message && <p style={styles.ok}>{message}</p>}
          {error && <p style={styles.error}>{error}</p>}
          <Button
            variant="primary"
            className="btn-block"
            type="submit"
            disabled={
              submitting ||
              (!issuedRecovery && (!recoveryPassword || recoveryPassword !== recoveryConfirm))
            }
          >
            {submitting
              ? "…"
              : issuedRecovery
                ? t("continue", locale)
                : t("recoverTitle", locale)}
          </Button>
          <button type="button" style={styles.linkBtn} onClick={() => setMode("login")}>
            {t("signIn", locale)}
          </button>
        </form>
      )}
    </div>
  );
}

function LocaleSwitch({
  locale,
  onChange,
}: {
  locale: Locale;
  onChange: (next: Locale) => void;
}) {
  return (
    <div style={{ display: "flex", justifyContent: "flex-end", gap: 8 }}>
      <button type="button" style={styles.linkBtn} onClick={() => onChange("es")} aria-pressed={locale === "es"}>
        ES
      </button>
      <button type="button" style={styles.linkBtn} onClick={() => onChange("en")} aria-pressed={locale === "en"}>
        EN
      </button>
    </div>
  );
}

const styles: Record<string, React.CSSProperties> = {
  page: {
    minHeight: "100vh",
    display: "grid",
    placeItems: "center",
    padding: 24,
    background: theme.gray100,
    fontFamily: theme.font,
    color: theme.black,
  },
  card: {
    width: "min(440px, 100%)",
    background: theme.white,
    borderRadius: 12,
    padding: 28,
    display: "grid",
    gap: 14,
    border: `1px solid ${theme.gray300}`,
    boxShadow: "0 8px 24px rgba(15,23,42,0.06)",
  },
  kicker: {
    margin: 0,
    textTransform: "uppercase",
    letterSpacing: "0.06em",
    fontSize: theme.type.kicker,
    color: theme.ink,
    opacity: 0.8,
  },
  title: { margin: 0, fontSize: theme.type.pageTitle, color: theme.ink, fontWeight: 600, fontFamily: theme.display },
  demo: {
    margin: 0,
    padding: "8px 10px",
    borderRadius: 8,
    background: "#fffbeb",
    color: "#92400e",
    fontSize: 12,
    border: "1px solid #fde68a",
  },
  sub: { margin: 0, fontSize: theme.type.body, opacity: 0.75 },
  callout: {
    background: theme.gray100,
    borderRadius: 8,
    padding: "10px 12px",
    display: "grid",
    gap: 6,
  },
  hint: { margin: 0, fontSize: 12, opacity: 0.85 },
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
  error: { margin: 0, color: theme.danger, fontSize: theme.type.body },
  ok: { margin: 0, color: theme.success, fontSize: theme.type.body },
  linkBtn: {
    border: "none",
    background: "transparent",
    color: theme.ink,
    textAlign: "left",
    padding: 0,
    cursor: "pointer",
    fontSize: 13,
    fontFamily: theme.font,
    textDecoration: "underline",
  },
};
