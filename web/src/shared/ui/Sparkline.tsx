type Props = {
  values: number[];
  width?: number;
  height?: number;
  stroke?: string;
  fill?: string;
  title?: string;
};

/** Tiny SVG sparkline for WoW KPI trends (higher = better visually up). */
export function Sparkline({
  values,
  width = 72,
  height = 24,
  stroke = "currentColor",
  fill = "transparent",
  title,
}: Props) {
  const pts = values.filter((v) => Number.isFinite(v));
  if (pts.length < 2) return null;

  const min = Math.min(...pts);
  const max = Math.max(...pts);
  const span = max - min || 1;
  const pad = 1;
  const innerW = width - pad * 2;
  const innerH = height - pad * 2;

  const coords = pts.map((v, i) => {
    const x = pad + (i / (pts.length - 1)) * innerW;
    const y = pad + innerH - ((v - min) / span) * innerH;
    return [x, y] as const;
  });

  const line = coords.map(([x, y], i) => `${i === 0 ? "M" : "L"}${x.toFixed(1)},${y.toFixed(1)}`).join(" ");
  const area = `${line} L${coords[coords.length - 1][0].toFixed(1)},${(height - pad).toFixed(1)} L${coords[0][0].toFixed(1)},${(height - pad).toFixed(1)} Z`;

  const last = pts[pts.length - 1];
  const prev = pts[pts.length - 2];
  const up = last >= prev;

  return (
    <svg
      width={width}
      height={height}
      viewBox={`0 0 ${width} ${height}`}
      role="img"
      aria-label={title || "Tendencia semanal"}
      style={{ display: "block", opacity: 0.85 }}
    >
      {title ? <title>{title}</title> : null}
      {fill !== "transparent" && <path d={area} fill={fill} opacity={0.25} />}
      <path d={line} fill="none" stroke={stroke} strokeWidth={1.5} strokeLinecap="round" strokeLinejoin="round" />
      <circle
        cx={coords[coords.length - 1][0]}
        cy={coords[coords.length - 1][1]}
        r={2}
        fill={up ? stroke : stroke}
      />
    </svg>
  );
}
