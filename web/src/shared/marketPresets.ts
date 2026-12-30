/** Country presets with DataForSEO location_code. User picks country; code stays hidden. */

export type MarketPreset = {
  country_iso: string;
  label: string;
  language_code: string;
  language_name: string;
  location_name: string;
  location_code: number;
  /** Optional market_id hint for secondary markets (2-letter). */
  market_id?: string;
  gsc_country?: string;
};

export const MARKET_PRESETS: MarketPreset[] = [
  {
    country_iso: "ES",
    label: "España",
    language_code: "es",
    language_name: "Spanish",
    location_name: "Spain",
    location_code: 2724,
    market_id: "es",
    gsc_country: "esp",
  },
  {
    country_iso: "MX",
    label: "México",
    language_code: "es",
    language_name: "Spanish",
    location_name: "Mexico",
    location_code: 2484,
    market_id: "mx",
    gsc_country: "mex",
  },
  {
    country_iso: "AR",
    label: "Argentina",
    language_code: "es",
    language_name: "Spanish",
    location_name: "Argentina",
    location_code: 2032,
    market_id: "ar",
    gsc_country: "arg",
  },
  {
    country_iso: "CO",
    label: "Colombia",
    language_code: "es",
    language_name: "Spanish",
    location_name: "Colombia",
    location_code: 2170,
    market_id: "co",
    gsc_country: "col",
  },
  {
    country_iso: "CL",
    label: "Chile",
    language_code: "es",
    language_name: "Spanish",
    location_name: "Chile",
    location_code: 2152,
    market_id: "cl",
    gsc_country: "chl",
  },
  {
    country_iso: "PE",
    label: "Perú",
    language_code: "es",
    language_name: "Spanish",
    location_name: "Peru",
    location_code: 2604,
    market_id: "pe",
    gsc_country: "per",
  },
  {
    country_iso: "IT",
    label: "Italia",
    language_code: "it",
    language_name: "Italian",
    location_name: "Italy",
    location_code: 2380,
    market_id: "it",
    gsc_country: "ita",
  },
  {
    country_iso: "FR",
    label: "Francia",
    language_code: "fr",
    language_name: "French",
    location_name: "France",
    location_code: 2250,
    market_id: "fr",
    gsc_country: "fra",
  },
  {
    country_iso: "PT",
    label: "Portugal",
    language_code: "pt",
    language_name: "Portuguese",
    location_name: "Portugal",
    location_code: 2620,
    market_id: "pt",
    gsc_country: "prt",
  },
  {
    country_iso: "BR",
    label: "Brasil",
    language_code: "pt",
    language_name: "Portuguese",
    location_name: "Brazil",
    location_code: 2076,
    market_id: "br",
    gsc_country: "bra",
  },
  {
    country_iso: "DE",
    label: "Alemania",
    language_code: "de",
    language_name: "German",
    location_name: "Germany",
    location_code: 2276,
    market_id: "de",
    gsc_country: "deu",
  },
  {
    country_iso: "GB",
    label: "Reino Unido",
    language_code: "en",
    language_name: "English",
    location_name: "United Kingdom",
    location_code: 2826,
    market_id: "uk",
    gsc_country: "gbr",
  },
  {
    country_iso: "US",
    label: "Estados Unidos",
    language_code: "en",
    language_name: "English",
    location_name: "United States",
    location_code: 2840,
    market_id: "us",
    gsc_country: "usa",
  },
  {
    country_iso: "NL",
    label: "Países Bajos",
    language_code: "nl",
    language_name: "Dutch",
    location_name: "Netherlands",
    location_code: 2528,
    market_id: "nl",
    gsc_country: "nld",
  },
  {
    country_iso: "BE",
    label: "Bélgica",
    language_code: "fr",
    language_name: "French",
    location_name: "Belgium",
    location_code: 2056,
    market_id: "be",
    gsc_country: "bel",
  },
  {
    country_iso: "CH",
    label: "Suiza",
    language_code: "de",
    language_name: "German",
    location_name: "Switzerland",
    location_code: 2756,
    market_id: "ch",
    gsc_country: "che",
  },
  {
    country_iso: "AT",
    label: "Austria",
    language_code: "de",
    language_name: "German",
    location_name: "Austria",
    location_code: 2040,
    market_id: "at",
    gsc_country: "aut",
  },
  {
    country_iso: "IE",
    label: "Irlanda",
    language_code: "en",
    language_name: "English",
    location_name: "Ireland",
    location_code: 2372,
    market_id: "ie",
    gsc_country: "irl",
  },
  {
    country_iso: "PL",
    label: "Polonia",
    language_code: "pl",
    language_name: "Polish",
    location_name: "Poland",
    location_code: 2616,
    market_id: "pl",
    gsc_country: "pol",
  },
  {
    country_iso: "SE",
    label: "Suecia",
    language_code: "sv",
    language_name: "Swedish",
    location_name: "Sweden",
    location_code: 2752,
    market_id: "se",
    gsc_country: "swe",
  },
];

const BY_ISO = new Map(MARKET_PRESETS.map((p) => [p.country_iso.toUpperCase(), p]));

export function findMarketPreset(countryIso: string | null | undefined): MarketPreset | undefined {
  const key = (countryIso || "").trim().toUpperCase();
  if (!key) return undefined;
  if (key === "UK") return BY_ISO.get("GB");
  return BY_ISO.get(key);
}

export function locationCodeForCountry(countryIso: string): number | undefined {
  return findMarketPreset(countryIso)?.location_code;
}
