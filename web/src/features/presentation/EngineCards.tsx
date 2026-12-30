import type {
  PresentationEngineOverview,
  PresentationRateBlock,
} from "../../shared/api/api";
import { theme } from "../../shared/theme";
import { deltaPpLabel, deltaTone, engineLabel, pctWithCi } from "./format";

type Props = {
  engines: PresentationEngineOverview[];
  variant: "brand" | "non_brand";
};

function RateCard({
  engine,
  block,
  deltaPp,
}: {
  engine: string;
  block: PresentationRateBlock;
  deltaPp: number | null;
}) {
  // Punto 3: low_sample → valor en gris y SIN flecha; flecha solo si delta_pp !== null.
  const low = block.low_sample;
  const delta = !low ? deltaPpLabel(deltaPp) : null;
  const tone = deltaTone(!low ? deltaPp : null);

  return (
    <article style={styles.card}>
      <h3 style={styles.engine}>{engineLabel(engine)}</h3>
      <p style={{ ...styles.value, color: low ? theme.gray300 : theme.black }}>
        {block.p == null ? "—" : pctWithCi(block)}
      </p>
      <p style={styles.denominator}>
        {block.k}/{block.n} prompts · n = {block.n}
      </p>
      <div style={styles.metaRow}>
        {low ? (
          <span style={styles.lowBadge} title="n &lt; 10: valor orientativo, sin flecha de tendencia">
            muestra baja (n&lt;10)
          </span>
        ) : null}
        {delta ? (
          <span
            style={{
              ...styles.delta,
              color:
                tone === "up"
                  ? theme.success
                  : tone === "down"
                    ? theme.danger
                    : theme.black,
            }}
            title="Variación vs semana previa (solo si las semanas son comparables)"
          >
            {delta} vs semana previa
          </span>
        ) : null}
        {!low && deltaPp == null ? (
          <span style={styles.noDelta} title="Semana no comparable con la previa o sin dato previo">
            sin delta (no comparable)
          </span>
        ) : null}
      </div>
    </article>
  );
}

/**
 * Punto 1+2: tarjetas por motor con su propio denominador.
 * Brand SIEMPRE en bloque separado (variant="brand"); nunca mezclado con no-marca.
 * No existe agregado combinado de motores.
 */
export function EngineCards({ engines, variant }: Props) {
  const title =
    variant === "brand" ? "Marca — visibilidad por motor" : "Visibilidad no marca por motor";
  const subtitle =
    variant === "brand"
      ? "Base: prompts de marca. Mismo motor, denominador distinto del total."
      : "Base: prompts sin marca (cluster distinto de brand). No es el total de Hoy.";

  return (
    <section style={styles.wrap}>
      <div style={styles.head}>
        <h2 style={styles.title}>{title}</h2>
        <p style={styles.subtitle}>{subtitle}</p>
      </div>
      {engines.length ? (
        <div style={styles.grid}>
          {engines.map((e) => (
            <RateCard
              key={e.engine}
              engine={e.engine}
              block={variant === "brand" ? e.brand : e.non_brand}
              deltaPp={variant === "brand" ? null : e.delta_pp}
            />
          ))}
        </div>
      ) : (
        <p style={styles.empty}>Sin datos para esta selección.</p>
      )}
    </section>
  );
}

const styles: Record<string, React.CSSProperties> = {
  wrap: {
    background: theme.white,
    border: `1px solid ${theme.gray300}`,
    borderRadius: theme.radius.md,
    padding: 16,
    display: "grid",
    gap: 12,
  },
  head: { display: "grid", gap: 2 },
  title: { margin: 0, fontSize: theme.type.section, color: theme.green400, fontWeight: 600 },
  subtitle: { margin: 0, fontSize: 12, opacity: 0.65 },
  grid: {
    display: "grid",
    gridTemplateColumns: "repeat(auto-fill, minmax(230px, 1fr))",
    gap: 12,
  },
  card: {
    border: `1px solid ${theme.gray300}`,
    borderRadius: theme.radius.md,
    padding: "12px 14px",
    display: "grid",
    gap: 6,
    background: theme.gray100,
  },
  engine: { margin: 0, fontSize: 14, fontWeight: 600, color: theme.green400 },
  value: { margin: 0, fontSize: 22, fontWeight: 600, lineHeight: 1.2 },
  denominator: { margin: 0, fontSize: 12, opacity: 0.7 },
  metaRow: { display: "flex", flexWrap: "wrap", gap: 6, alignItems: "center", minHeight: 20 },
  lowBadge: {
    fontSize: 10,
    fontWeight: 600,
    background: "#eee",
    color: "#666",
    padding: "2px 8px",
    borderRadius: 999,
  },
  delta: { fontSize: 12, fontWeight: 600 },
  noDelta: { fontSize: 11, opacity: 0.55 },
  empty: { margin: 0, fontSize: 13, opacity: 0.6 },
};
