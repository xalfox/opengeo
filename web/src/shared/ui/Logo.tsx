type Props = {
  size?: number;
  wordmark?: boolean;
  inverted?: boolean;
};

export function Logo({ size = 28, wordmark = true, inverted = false }: Props) {
  const ink = inverted ? "#F8FAFC" : "#0F172A";
  return (
    <span className="og-logo" style={{ display: "inline-flex", alignItems: "center", gap: 10 }}>
      <svg width={size} height={size} viewBox="0 0 32 32" aria-hidden="true">
        <rect width="32" height="32" rx="8" fill="#2563EB" />
        <path d="M8 20.5 13 12l4 6 3-4 4 6.5" fill="none" stroke="#FFFFFF" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" />
      </svg>
      {wordmark ? (
        <span style={{ display: "grid", lineHeight: 1.1 }}>
          <strong style={{ fontFamily: "'Inter', system-ui, sans-serif", fontSize: 16, color: ink, fontWeight: 600 }}>
            OpenGEO
          </strong>
          <span style={{ fontSize: 11, color: inverted ? "rgba(248,250,252,0.7)" : "#64748B" }}>
            GEO / AEO analytics
          </span>
        </span>
      ) : null}
    </span>
  );
}
