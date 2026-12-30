// Display-only brand config for the UI. Set VITE_BRAND_NAME / VITE_BRAND_DOMAIN at build time.
// The backend measures against BRAND_NAME / BRAND_DOMAIN; these only drive labels and highlighting.
const env = ((import.meta as unknown as { env?: Record<string, string | undefined> }).env ?? {}) as Record<
  string,
  string | undefined
>;

export const BRAND_NAME = env.VITE_BRAND_NAME?.trim() || "Acme";
export const BRAND_DOMAIN = env.VITE_BRAND_DOMAIN?.trim() || "acme.example";
export const BRAND_NEEDLES = [BRAND_NAME, BRAND_DOMAIN, `blog.${BRAND_DOMAIN}`];

export function isBrandDomain(domain: string): boolean {
  const d = domain.toLowerCase().replace(/^www\./, "");
  return d === BRAND_DOMAIN || d.endsWith(`.${BRAND_DOMAIN}`);
}
