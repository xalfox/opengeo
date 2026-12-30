import { useCallback, useEffect, useState, type CSSProperties } from "react";
import { useSearchParams } from "react-router-dom";
import {
  ApiError,
  api,
  type BrandCitationDomain,
  type BrandCitationEvent,
  type BrandCitationPage,
  type BrandCitationSummary,
} from "../../shared/api/api";
import { Button } from "../../shared/ui/Button";
import { DataTable } from "../../shared/ui/DataTable";
import { ErrorBanner } from "../../shared/ui/ErrorBanner";
import { theme } from "../../shared/theme";
import { BrandIndexCard } from "./BrandIndexCard";

export function BrandCitationsTab() {
  const [params, setParams] = useSearchParams();
  const week = params.get("week") || undefined;
  const [summary, setSummary] = useState<BrandCitationSummary | null>(null);
  const [domains, setDomains] = useState<BrandCitationDomain[]>([]);
  const [pages, setPages] = useState<BrandCitationPage[]>([]);
  const [events, setEvents] = useState<BrandCitationEvent[]>([]);
  const [domain, setDomain] = useState<string | null>(null);
  const [pageUrl, setPageUrl] = useState<string | null>(null);
  const [openEvent, setOpenEvent] = useState<number | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [sum, list] = await Promise.all([
        api.brandCitationSummary(week),
        api.brandCitationDomains(week),
      ]);
      setSummary(sum);
      setDomains(list.items || []);
      setDomain(null);
      setPages([]);
      setPageUrl(null);
      setEvents([]);
      setOpenEvent(null);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "No se pudo cargar el índice de citas.");
    } finally {
      setLoading(false);
    }
  }, [week]);

  useEffect(() => {
    void load();
  }, [load]);

  async function openDomain(next: string) {
    setDomain(next);
    setPageUrl(null);
    setEvents([]);
    setOpenEvent(null);
    setError(null);
    try {
      const payload = await api.brandCitationPages(next, summary?.week || week);
      setPages(payload.items || []);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "No se pudieron cargar las páginas.");
    }
  }

  async function openPage(url: string) {
    setPageUrl(url);
    setOpenEvent(null);
    setError(null);
    try {
      const payload = await api.brandCitationEvents(url, summary?.week || week);
      setEvents(payload.items || []);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "No se pudo cargar el detalle.");
    }
  }

  const weeks = summary?.weeks || [];

  return (
    <div style={{ display: "grid", gap: 16 }}>
      <div style={{ display: "flex", gap: 8, alignItems: "center", flexWrap: "wrap" }}>
        <label htmlFor="brand-citation-week">Semana</label>
        <select
          id="brand-citation-week"
          value={week || summary?.week || ""}
          onChange={(event) => {
            const next = event.target.value;
            const copy = new URLSearchParams(params);
            if (next) copy.set("week", next);
            else copy.delete("week");
            setParams(copy);
          }}
        >
          {weeks.length === 0 ? <option value="">Sin snapshots</option> : null}
          {weeks.map((item) => (
            <option key={item} value={item}>
              {item}
            </option>
          ))}
        </select>
      </div>

      {error ? <ErrorBanner message={error} /> : null}
      <BrandIndexCard summary={summary} loading={loading} />

      <section style={panel}>
        <h2 style={heading}>Dominios propios</h2>
        <p style={hint}>
          El dominio configurado y sus subdominios. Un perfil de LinkedIn, YouTube, X o Crunchbase aparece solo si
          esa URL fue fuente de una respuesta que ya cita el dominio.
        </p>
        <DataTable
          empty={
            !loading && domains.length === 0 ? (
              <p style={hint}>Sin dominios propios en este snapshot.</p>
            ) : null
          }
        >
          <table className="data-table">
            <thead>
              <tr>
                <th>Dominio</th>
                <th>Citas</th>
                <th>URLs</th>
                <th>Mejor posición</th>
                <th>Volumen AI</th>
              </tr>
            </thead>
            <tbody>
              {domains.map((row) => (
                <tr key={row.domain}>
                  <td>
                    <button type="button" style={linkButton} onClick={() => void openDomain(row.domain)}>
                      {row.domain}
                    </button>
                  </td>
                  <td>{row.citations}</td>
                  <td>{row.urls}</td>
                  <td>{row.best_rank ?? "—"}</td>
                  <td>{row.ai_search_volume ?? 0}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </DataTable>
      </section>

      {domain ? (
        <section style={panel}>
          <div style={{ display: "flex", justifyContent: "space-between", gap: 8, flexWrap: "wrap" }}>
            <h2 style={heading}>Páginas de {domain}</h2>
            <Button variant="secondary" onClick={() => setDomain(null)}>
              Volver a dominios
            </Button>
          </div>
          <DataTable
            empty={pages.length === 0 ? <p style={hint}>Sin páginas propias en este dominio.</p> : null}
          >
            <table className="data-table">
              <thead>
                <tr>
                  <th>URL</th>
                  <th>Citas</th>
                  <th>Mejor posición</th>
                  <th>Volumen AI</th>
                </tr>
              </thead>
              <tbody>
                {pages.map((row) => (
                  <tr key={row.url}>
                    <td>
                      <button type="button" style={linkButton} onClick={() => void openPage(row.url)}>
                        {row.title || row.url}
                      </button>
                      <div style={hint}>{row.url}</div>
                    </td>
                    <td>{row.citations}</td>
                    <td>{row.best_rank ?? "—"}</td>
                    <td>{row.ai_search_volume ?? 0}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </DataTable>
        </section>
      ) : null}

      {pageUrl ? (
        <section style={panel}>
          <div style={{ display: "flex", justifyContent: "space-between", gap: 8, flexWrap: "wrap" }}>
            <h2 style={heading}>Respuestas que citan la página</h2>
            <Button
              variant="secondary"
              onClick={() => {
                setPageUrl(null);
                setEvents([]);
                setOpenEvent(null);
              }}
            >
              Volver a páginas
            </Button>
          </div>
          <p style={hint}>{pageUrl}</p>
          {events.length === 0 ? <p style={hint}>Sin respuestas guardadas para esta URL.</p> : null}
          <div style={{ display: "grid", gap: 10 }}>
            {events.map((event) => {
              const open = openEvent === event.id;
              return (
                <article key={event.id} style={eventCard}>
                  <button type="button" style={linkButton} onClick={() => setOpenEvent(open ? null : event.id)}>
                    {event.question || "Respuesta sin pregunta"}
                  </button>
                  <p style={hint}>
                    Posición {event.rank ?? "—"} · volumen {event.ai_search_volume ?? 0}
                    {event.platform ? ` · ${event.platform}` : ""}
                  </p>
                  {event.snippet ? <p style={{ margin: "6px 0" }}>{event.snippet}</p> : null}
                  {open ? (
                    <pre style={answer}>
                      {event.answer || "Esta respuesta no trae texto en el índice."}
                    </pre>
                  ) : null}
                </article>
              );
            })}
          </div>
        </section>
      ) : null}
    </div>
  );
}

const panel: CSSProperties = {
  background: theme.white,
  border: `1px solid ${theme.gray300}`,
  borderRadius: 12,
  padding: 16,
};

const heading: CSSProperties = { margin: "0 0 8px", color: theme.green400, fontSize: 16 };
const hint: CSSProperties = { margin: "0 0 8px", fontSize: 12, opacity: 0.7 };
const linkButton: CSSProperties = {
  background: "none",
  border: "none",
  padding: 0,
  color: theme.green400,
  fontWeight: 600,
  cursor: "pointer",
  textAlign: "left",
  font: "inherit",
};
const eventCard: CSSProperties = {
  borderTop: `1px solid ${theme.gray300}`,
  paddingTop: 8,
};
const answer: CSSProperties = {
  whiteSpace: "pre-wrap",
  fontFamily: theme.font,
  fontSize: 13,
  background: theme.gray100,
  padding: 12,
  borderRadius: 8,
  margin: "8px 0 0",
};
