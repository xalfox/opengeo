import { Suspense, lazy, useEffect, useState } from "react";
import { NavLink, Navigate, Route, Routes, useLocation } from "react-router-dom";
import "@fontsource/inter/400.css";
import "@fontsource/inter/500.css";
import "@fontsource/inter/600.css";
import { LoginPage } from "../features/auth";
import { OnboardingWizard } from "../features/onboarding";
import { AuthProvider, useAuth } from "../shared/auth/AuthContext";
import { DataScopeProvider, useDataScope } from "../shared/DataScopeContext";
import { MarketSwitcher, marketOptionLabel, type MarketOption } from "../shared/MarketSwitcher";
import { adminApi, api, authApi, getActiveMarket } from "../shared/api/api";
import { buttonClass } from "../shared/ui/Button";
import { Logo } from "../shared/ui/Logo";
import { isFeatureEnabled } from "./features";
import { NAV_GROUPS, findNavItem } from "./nav";
import "./shell.css";

const TodayTab = lazy(() =>
  import("../features/today").then((m) => ({ default: m.TodayTab })),
);
const OpportunitiesTab = lazy(() =>
  import("../features/opportunities").then((m) => ({ default: m.OpportunitiesTab })),
);
const PresentationTab = lazy(() =>
  import("../features/presentation").then((m) => ({ default: m.PresentationTab })),
);
const ExecutiveTab = lazy(() =>
  import("../features/executive").then((m) => ({ default: m.ExecutiveTab })),
);
const CompetitorsTab = lazy(() =>
  import("../features/competitors").then((m) => ({ default: m.CompetitorsTab })),
);
const CitationsTab = lazy(() =>
  import("../features/citations").then((m) => ({ default: m.CitationsTab })),
);
const BrandCitationsTab = lazy(() =>
  import("../features/brand-citations").then((m) => ({ default: m.BrandCitationsTab })),
);
const DetailTab = lazy(() =>
  import("../features/detail").then((m) => ({ default: m.DetailTab })),
);
const PromptsPanel = lazy(() =>
  import("../features/prompts").then((m) => ({ default: m.PromptsPanel })),
);
const RunsPanel = lazy(() =>
  import("../features/runs").then((m) => ({ default: m.RunsPanel })),
);
const LiveTestPanel = lazy(() =>
  import("../features/live").then((m) => ({ default: m.LiveTestPanel })),
);
const SettingsPanel = lazy(() =>
  import("../features/settings").then((m) => ({ default: m.SettingsPanel })),
);
const SharePage = lazy(() =>
  import("../features/share/SharePage").then((m) => ({ default: m.SharePage })),
);
const TopicsTab = lazy(() =>
  import("../features/topics").then((m) => ({ default: m.TopicsTab })),
);

const brandIndexOn = isFeatureEnabled("brand_index");

export default function App() {
  return (
    <AuthProvider>
      <AuthGate />
    </AuthProvider>
  );
}

function AuthGate() {
  const { user, loading } = useAuth();
  const location = useLocation();
  const isShare = location.pathname.startsWith("/share/");
  if (isShare) {
    return (
      <Suspense fallback={<p className="empty-state">Cargando…</p>}>
        <Routes>
          <Route path="/share/:token" element={<SharePage />} />
        </Routes>
      </Suspense>
    );
  }
  if (loading) {
    return (
      <div className="auth-loading">
        <p>Cargando sesión…</p>
      </div>
    );
  }
  if (!user) return <LoginPage />;
  return (
    <DataScopeProvider>
      <SetupGate />
    </DataScopeProvider>
  );
}

function SetupGate() {
  const [checking, setChecking] = useState(true);
  const [complete, setComplete] = useState(false);
  const [tick, setTick] = useState(0);

  useEffect(() => {
    let cancelled = false;
    setChecking(true);
    void adminApi
      .setupStatus()
      .then((status) => {
        if (!cancelled) setComplete(Boolean(status.complete));
      })
      .catch(() => {
        // If setup status fails, do not lock the user out of the shell forever.
        if (!cancelled) setComplete(true);
      })
      .finally(() => {
        if (!cancelled) setChecking(false);
      });
    return () => {
      cancelled = true;
    };
  }, [tick]);

  if (checking) {
    return (
      <div className="auth-loading">
        <p>Comprobando configuración…</p>
      </div>
    );
  }
  if (!complete) {
    return <OnboardingWizard onComplete={() => setTick((n) => n + 1)} />;
  }
  return <AppShell />;
}

function AppShell() {
  const { error: scopeError } = useDataScope();
  const { user, logout, isAdmin } = useAuth();
  const location = useLocation();
  const [navOpen, setNavOpen] = useState(false);
  const [market, setMarket] = useState<MarketOption | null>(null);
  const [demoMode, setDemoMode] = useState(false);
  const current = findNavItem(location.pathname);

  useEffect(() => {
    void api
      .markets()
      .then((payload) => {
        const active = getActiveMarket();
        setMarket((payload.items || []).find((item) => item.market_id === active) || null);
      })
      .catch(() => setMarket(null));
    void authApi
      .loginHints()
      .then((hints) => setDemoMode(Boolean(hints.demo_mode)))
      .catch(() => setDemoMode(false));
  }, []);

  useEffect(() => {
    setNavOpen(false);
  }, [location.pathname]);

  const groups = NAV_GROUPS.filter((group) => !group.adminOnly || isAdmin).map((group) => ({
    ...group,
    items: group.items.filter((item) => !item.adminOnly || isAdmin),
  }));

  return (
    <div className="app-shell">
      {navOpen ? (
        <button type="button" className="sidebar-backdrop" aria-label="Cerrar menú" onClick={() => setNavOpen(false)} />
      ) : null}
      <aside className={navOpen ? "sidebar is-open" : "sidebar"} aria-label="Navegación principal">
        <div className="sidebar-brand">
          <Logo />
        </div>
        <nav className="sidebar-nav">
          {groups.map((group) => (
            <div key={group.label} className="nav-group">
              <p className="nav-group-label">{group.label}</p>
              {group.items.map((item) => (
                <NavLink
                  key={item.to}
                  to={item.to}
                  className={({ isActive }) => (isActive ? "nav-link is-active" : "nav-link")}
                >
                  {item.label}
                </NavLink>
              ))}
            </div>
          ))}
        </nav>
      </aside>

      <div className="main-col">
        <header className="topbar">
          <button type="button" className="menu-btn" aria-label="Abrir menú" onClick={() => setNavOpen(true)}>
            <span />
            <span />
            <span />
          </button>
          <div className="topbar-titles">
            <h1>{current.label}</h1>
            <p>{current.description}</p>
          </div>
          <MarketSwitcher />
          <div className="user-menu">
            <span className="user-email">{user?.email}</span>
            <span className="role-badge">{user?.role}</span>
            <button type="button" className={buttonClass("secondary")} onClick={() => void logout()}>
              Salir
            </button>
          </div>
        </header>

        <div className="canvas">
          {demoMode ? (
            <p className="demo-banner">
              <strong>Demostración.</strong> Marcas ficticias y datos sintéticos. Estas cifras no son mediciones reales.
            </p>
          ) : null}
          {market && !market.is_base ? (
            <p className="market-banner">
              <strong>
                {marketOptionLabel(market)}
                {market.country_iso ? ` · ${market.country_iso}` : ""}
              </strong>
              . Este corpus no incluye los datos del mercado base.
            </p>
          ) : null}
          {scopeError ? <p className="scope-error">{scopeError}</p> : null}
          <Suspense fallback={<p className="empty-state">Cargando…</p>}>
            <Routes>
              <Route path="/" element={<Navigate to="/today" replace />} />
              <Route path="/today" element={<TodayTab />} />
              <Route path="/opportunities" element={<OpportunitiesTab />} />
              <Route path="/visibility" element={<PresentationTab />} />
              <Route path="/visibility-v2" element={<Navigate to="/visibility" replace />} />
              <Route path="/executive" element={<ExecutiveTab />} />
              <Route path="/citations" element={<CitationsTab />} />
              <Route
                path="/brand-citations"
                element={brandIndexOn ? <BrandCitationsTab /> : <Navigate to="/today" replace />}
              />
              <Route path="/topics" element={<TopicsTab />} />
              <Route path="/competitors" element={<CompetitorsTab />} />
              <Route path="/detail" element={<DetailTab />} />
              <Route path="/prompts" element={isAdmin ? <PromptsPanel /> : <Navigate to="/today" replace />} />
              <Route path="/runs" element={isAdmin ? <RunsPanel /> : <Navigate to="/today" replace />} />
              <Route path="/live" element={isAdmin ? <LiveTestPanel /> : <Navigate to="/today" replace />} />
              <Route path="/settings" element={isAdmin ? <SettingsPanel /> : <Navigate to="/today" replace />} />
              <Route path="*" element={<Navigate to="/today" replace />} />
            </Routes>
          </Suspense>
        </div>
      </div>
    </div>
  );
}
