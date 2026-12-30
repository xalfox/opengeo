import { useEffect, useState, type FormEvent } from "react";
import { api } from "../../shared/api/api";
import { findMarketPreset, MARKET_PRESETS } from "../../shared/marketPresets";

type PromptOption = { prompt_id: string; text?: string };

const card = {
  border: "1px solid var(--line, #e4e4e7)",
  borderRadius: 12,
  padding: 16,
  marginBottom: 16,
};

export function MarketsCard() {
  const defaultPreset = findMarketPreset("IT") || MARKET_PRESETS[0];
  const [prompts, setPrompts] = useState<PromptOption[]>([]);
  const [selected, setSelected] = useState<string[]>([]);
  const [mode, setMode] = useState<"research" | "translate" | "translate_and_research">("research");
  const [message, setMessage] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [countryIso, setCountryIso] = useState(defaultPreset.country_iso);
  const [marketId, setMarketId] = useState(defaultPreset.market_id || "it");
  const [label, setLabel] = useState(defaultPreset.label);
  const [languageCode, setLanguageCode] = useState(defaultPreset.language_code);
  const [languageName, setLanguageName] = useState(defaultPreset.language_name);
  const [locationName, setLocationName] = useState(defaultPreset.location_name);
  const [locationCode, setLocationCode] = useState(defaultPreset.location_code);
  const [gscCountry, setGscCountry] = useState(defaultPreset.gsc_country || "");
  const [showAdvanced, setShowAdvanced] = useState(false);

  useEffect(() => {
    void api
      .prompts({ status: "active" })
      .then((items) => {
        setPrompts(items.map((item) => ({ prompt_id: item.prompt_id, text: item.text })));
      })
      .catch(() => setPrompts([]));
  }, []);

  function applyCountry(iso: string) {
    const preset = findMarketPreset(iso);
    if (!preset) return;
    setCountryIso(preset.country_iso);
    setMarketId(preset.market_id || preset.country_iso.toLowerCase());
    setLabel(preset.label);
    setLanguageCode(preset.language_code);
    setLanguageName(preset.language_name);
    setLocationName(preset.location_name);
    setLocationCode(preset.location_code);
    setGscCountry(preset.gsc_country || "");
  }

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setBusy(true);
    setError(null);
    setMessage(null);
    try {
      const created = await api.createMarket({
        market_id: marketId,
        label,
        country_iso: countryIso,
        language_code: languageCode,
        language_name: languageName,
        location_name: locationName,
        location_code: locationCode || undefined,
        gsc_country: gscCountry,
        onboarding: mode,
        seed_prompt_ids: mode === "research" ? [] : selected,
      });
      const seeded = Array.isArray(created.seeded) ? created.seeded.length : 0;
      setMessage(
        mode === "research"
          ? "Mercado en revisión, sin prompts. La investigación se lanza desde Prompts."
          : `Mercado en revisión con ${seeded} prompts semilla. El cron sigue apagado.`,
      );
    } catch (err) {
      setError(err instanceof Error ? err.message : "No se pudo crear el mercado");
    } finally {
      setBusy(false);
    }
  }

  return (
    <section style={card}>
      <h2 style={{ marginTop: 0 }}>Añadir mercado</h2>
      <p style={{ fontSize: 14 }}>
        El mercado base se confirma en el onboarding. Aquí solo añades mercados extra.
        Elige el país: idioma y location code de DataForSEO se rellenan solos.
      </p>
      {error && <p style={{ color: "#b42318" }}>{error}</p>}
      {message && <p style={{ color: "#067647" }}>{message}</p>}
      <form onSubmit={(event) => void submit(event)} style={{ display: "grid", gap: 8, maxWidth: 520 }}>
        <label>
          País
          <select value={countryIso} onChange={(event) => applyCountry(event.target.value)} required>
            {MARKET_PRESETS.map((preset) => (
              <option key={preset.country_iso} value={preset.country_iso}>
                {preset.label} ({preset.country_iso})
              </option>
            ))}
          </select>
        </label>
        <input
          name="market_id"
          placeholder="Id (it)"
          required
          pattern="[a-z]{2}"
          value={marketId}
          onChange={(event) => setMarketId(event.target.value)}
        />
        <input
          name="label"
          placeholder="Nombre"
          required
          value={label}
          onChange={(event) => setLabel(event.target.value)}
        />
        <p style={{ margin: 0, fontSize: 13, opacity: 0.75 }}>
          Idioma: {languageName} ({languageCode}) · Location: {locationName}
        </p>
        <button type="button" onClick={() => setShowAdvanced((v) => !v)} style={{ justifySelf: "start" }}>
          {showAdvanced ? "Ocultar detalles técnicos" : "Mostrar detalles técnicos"}
        </button>
        {showAdvanced && (
          <>
            <input
              name="language_code"
              placeholder="Idioma"
              required
              value={languageCode}
              onChange={(event) => setLanguageCode(event.target.value)}
            />
            <input
              name="language_name"
              placeholder="Nombre del idioma"
              required
              value={languageName}
              onChange={(event) => setLanguageName(event.target.value)}
            />
            <input
              name="location_name"
              placeholder="Location DataForSEO"
              required
              value={locationName}
              onChange={(event) => setLocationName(event.target.value)}
            />
            <input
              name="location_code"
              placeholder="Location code"
              type="number"
              value={locationCode}
              onChange={(event) => setLocationCode(Number(event.target.value) || 0)}
            />
            <input
              name="gsc_country"
              placeholder="País GSC (ita)"
              value={gscCountry}
              onChange={(event) => setGscCountry(event.target.value)}
            />
          </>
        )}
        {!showAdvanced && (
          <>
            <input type="hidden" name="language_code" value={languageCode} />
            <input type="hidden" name="language_name" value={languageName} />
            <input type="hidden" name="location_name" value={locationName} />
            <input type="hidden" name="location_code" value={locationCode} />
            <input type="hidden" name="gsc_country" value={gscCountry} />
          </>
        )}
        <label>
          Alta
          <select value={mode} onChange={(event) => setMode(event.target.value as typeof mode)}>
            <option value="research">Desde cero</option>
            <option value="translate">Traducir una selección</option>
            <option value="translate_and_research">Selección y luego investigar</option>
          </select>
        </label>
        {mode !== "research" && (
          <select
            multiple
            aria-label="Prompts base"
            value={selected}
            onChange={(event) =>
              setSelected(Array.from(event.target.selectedOptions).map((option) => option.value))
            }
            style={{ minHeight: 120 }}
          >
            {prompts.map((item) => (
              <option key={item.prompt_id} value={item.prompt_id}>
                {item.prompt_id} · {(item.text || "").slice(0, 80)}
              </option>
            ))}
          </select>
        )}
        <button type="submit" disabled={busy || !locationCode}>
          {busy ? "Creando…" : "Crear en revisión"}
        </button>
      </form>
    </section>
  );
}
