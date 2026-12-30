import { useEffect, useState } from "react";
import { api, getActiveMarket, setActiveMarket } from "./api/api";

export type MarketOption = {
  market_id: string;
  label: string;
  language_code?: string;
  language_name?: string;
  country_iso?: string;
  is_base?: number;
};

const LANGUAGE_ES: Record<string, string> = {
  es: "español",
  it: "italiano",
  en: "inglés",
  fr: "francés",
  pt: "portugués",
  de: "alemán",
};

export function languageLabel(market: MarketOption): string {
  const code = (market.language_code || "").toLowerCase();
  return LANGUAGE_ES[code] || market.language_name || code;
}

export function marketOptionLabel(market: MarketOption): string {
  const language = languageLabel(market);
  return language ? `${market.label} · ${language}` : market.label;
}

export function MarketSwitcher() {
  const [markets, setMarkets] = useState<MarketOption[]>([]);
  const [value, setValue] = useState(getActiveMarket());

  useEffect(() => {
    void api
      .markets()
      .then((payload) => {
        const items = payload.items || [];
        setMarkets(items);
        if (!items.some((item) => item.market_id === getActiveMarket()) && items[0]) {
          setActiveMarket(items[0].market_id);
          setValue(items[0].market_id);
        }
      })
      .catch(() => {
        setMarkets([{ market_id: "es", label: "España", language_code: "es", country_iso: "ES", is_base: 1 }]);
      });
  }, []);

  const options = markets.length
    ? markets
    : [{ market_id: "es", label: "España", language_code: "es" }];

  return (
    <label style={{ display: "flex", alignItems: "center", gap: 8, fontSize: 13 }}>
      Mercado
      <select
        aria-label="Mercado"
        value={value}
        onChange={(event) => {
          const next = event.target.value;
          setActiveMarket(next);
          setValue(next);
          window.location.reload();
        }}
      >
        {options.map((item) => (
          <option key={item.market_id} value={item.market_id}>
            {marketOptionLabel(item)}
          </option>
        ))}
      </select>
    </label>
  );
}
