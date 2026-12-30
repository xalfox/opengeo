export type Locale = "es" | "en";

const STORAGE_KEY = "opengeo_locale";

const MESSAGES: Record<Locale, Record<string, string>> = {
  es: {
    product: "OpenGEO",
    loginTitle: "Monitor de visibilidad GEO/AEO",
    loginSub: "Acceso para correos autorizados.",
    setupTitle: "Crear el primer administrador",
    setupSub: "Esta instalación aún no tiene usuarios. Usa el token de instalación y elige un email y una contraseña de al menos 10 caracteres.",
    installToken: "Token de instalación",
    email: "Email",
    password: "Contraseña",
    confirmPassword: "Confirmar contraseña",
    signIn: "Entrar",
    signingIn: "Entrando…",
    createAdmin: "Crear administrador",
    recover: "¿No puedes entrar? Recuperar acceso",
    recoverTitle: "Recuperar acceso",
    recoverSub: "Usa el código de recuperación que guardaste al crear el administrador. No se envía por email.",
    recoveryCode: "Código de recuperación",
    saveRecovery: "Guarda este código. Solo se muestra una vez.",
    continue: "He guardado el código · Continuar",
    loadingSession: "Cargando sesión…",
    language: "Idioma",
  },
  en: {
    product: "OpenGEO",
    loginTitle: "GEO/AEO visibility monitor",
    loginSub: "Sign in with an authorized email.",
    setupTitle: "Create the first administrator",
    setupSub: "This installation has no users yet. Enter the install token and choose an email and a password of at least 10 characters.",
    installToken: "Install token",
    email: "Email",
    password: "Password",
    confirmPassword: "Confirm password",
    signIn: "Sign in",
    signingIn: "Signing in…",
    createAdmin: "Create administrator",
    recover: "Can't sign in? Recover access",
    recoverTitle: "Recover access",
    recoverSub: "Use the recovery code saved when the administrator was created. Email is not used.",
    recoveryCode: "Recovery code",
    saveRecovery: "Save this code. It is shown only once.",
    continue: "I saved the code · Continue",
    loadingSession: "Loading session…",
    language: "Language",
  },
};

export function getLocale(): Locale {
  const stored = localStorage.getItem(STORAGE_KEY);
  if (stored === "en" || stored === "es") return stored;
  return navigator.language.toLowerCase().startsWith("en") ? "en" : "es";
}

export function setLocale(locale: Locale): void {
  localStorage.setItem(STORAGE_KEY, locale);
}

export function t(key: string, locale: Locale = getLocale()): string {
  return MESSAGES[locale][key] || MESSAGES.es[key] || key;
}
