import { createContext, useCallback, useContext, useEffect, useMemo, useState } from "react";
import { authApi, type AuthUser } from "../api/api";

export type AuthAction =
  | "admin"
  | "mutate_runs"
  | "mutate_prompts"
  | "mutate_competitors"
  | "mutate_live"
  | "mutate_research"
  | "mutate_settings"
  | "generate_opportunities"
  | "mutate_opportunities";

type AuthContextValue = {
  user: AuthUser | null;
  loading: boolean;
  error: string | null;
  login: (email: string, password: string) => Promise<void>;
  logout: () => Promise<void>;
  refresh: () => Promise<void>;
  can: (action: AuthAction) => boolean;
  isAdmin: boolean;
};

const AuthContext = createContext<AuthContextValue | null>(null);

function canForRole(role: AuthUser["role"] | undefined, action: AuthAction): boolean {
  if (!role) return false;
  if (action === "mutate_opportunities") return true;
  if (role === "admin") return true;
  return false;
}

export function AuthProvider({ children }: { children: React.ReactNode }) {
  const [user, setUser] = useState<AuthUser | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const refresh = useCallback(async () => {
    try {
      const res = await authApi.me();
      setUser(res.user);
      setError(null);
    } catch {
      setUser(null);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void refresh();
  }, [refresh]);

  const login = useCallback(async (email: string, password: string) => {
    setError(null);
    const res = await authApi.login(email, password);
    setUser(res.user);
  }, []);

  const logout = useCallback(async () => {
    try {
      await authApi.logout();
    } finally {
      setUser(null);
    }
  }, []);

  const value = useMemo<AuthContextValue>(
    () => ({
      user,
      loading,
      error,
      login,
      logout,
      refresh,
      can: (action) => canForRole(user?.role, action),
      isAdmin: user?.role === "admin",
    }),
    [user, loading, error, login, logout, refresh],
  );

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthContextValue {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error("useAuth must be used within AuthProvider");
  return ctx;
}
