import { useEffect, useId, useLayoutEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { getMetric, type MetricDefinition } from "../metrics/definitions";
import { theme } from "../theme";

type Props = {
  metricId?: string;
  metric?: MetricDefinition;
  /** Live base: n, universe, week or month. */
  base?: string;
  /** Compact trigger next to a label */
  size?: "sm" | "md";
};

type TipPos = { top: number; left: number; place: "above" | "below" };

const TIP_WIDTH = 300;
const GAP = 8;

/**
 * Accessible metric info tip: hover / focus / click, Escape to close.
 * Portaled to document.body so parent opacity / uppercase / overflow never leak in.
 */
export function InfoTip({ metricId, metric: metricProp, base, size = "sm" }: Props) {
  const metric = metricProp ?? (metricId ? getMetric(metricId) : undefined);
  const tipId = useId();
  const [open, setOpen] = useState(false);
  const [pos, setPos] = useState<TipPos | null>(null);
  const btnRef = useRef<HTMLButtonElement>(null);
  const tipRef = useRef<HTMLDivElement>(null);
  const closeTimer = useRef<number | null>(null);

  function clearCloseTimer() {
    if (closeTimer.current != null) {
      window.clearTimeout(closeTimer.current);
      closeTimer.current = null;
    }
  }

  function openTip() {
    clearCloseTimer();
    setOpen(true);
  }

  function closeTip() {
    clearCloseTimer();
    setOpen(false);
    setPos(null);
  }

  function scheduleClose() {
    clearCloseTimer();
    closeTimer.current = window.setTimeout(closeTip, 120);
  }

  useEffect(() => () => clearCloseTimer(), []);

  useEffect(() => {
    if (!open) return;
    function onKey(e: KeyboardEvent) {
      if (e.key === "Escape") closeTip();
    }
    function onDoc(e: MouseEvent) {
      if (
        !btnRef.current?.contains(e.target as Node) &&
        !tipRef.current?.contains(e.target as Node)
      ) {
        closeTip();
      }
    }
    function onScroll() {
      closeTip();
    }
    document.addEventListener("keydown", onKey);
    document.addEventListener("mousedown", onDoc);
    window.addEventListener("scroll", onScroll, true);
    window.addEventListener("resize", onScroll);
    return () => {
      document.removeEventListener("keydown", onKey);
      document.removeEventListener("mousedown", onDoc);
      window.removeEventListener("scroll", onScroll, true);
      window.removeEventListener("resize", onScroll);
    };
  }, [open]);

  useLayoutEffect(() => {
    if (!open || !btnRef.current || !tipRef.current) return;
    const rect = btnRef.current.getBoundingClientRect();
    const tipH = tipRef.current.offsetHeight;
    const tipW = tipRef.current.offsetWidth || TIP_WIDTH;
    const spaceBelow = window.innerHeight - rect.bottom;
    const place: "above" | "below" = spaceBelow < tipH + GAP + 12 ? "above" : "below";
    const rawLeft = rect.left + rect.width / 2 - tipW / 2;
    const left = Math.min(Math.max(12, rawLeft), window.innerWidth - tipW - 12);
    const top = place === "below" ? rect.bottom + GAP : Math.max(12, rect.top - tipH - GAP);
    setPos({ top, left, place });
  }, [open, metric?.id]);

  if (!metric) return null;

  const tip = open
    ? createPortal(
        <div
          ref={tipRef}
          id={tipId}
          role="tooltip"
          style={{
            ...styles.tip,
            top: pos?.top ?? 0,
            left: pos?.left ?? 0,
            visibility: pos ? "visible" : "hidden",
          }}
          onMouseEnter={openTip}
          onMouseLeave={scheduleClose}
        >
          <strong style={styles.tipTitle}>{metric.label}</strong>
          <p style={styles.tipP}>{metric.shortDefinition}</p>
          {base ? (
            <p style={styles.tipP}>
              <span style={styles.metaLabel}>Base </span>
              {base}
            </p>
          ) : null}
          <p style={styles.tipP}>{metric.interpretation}</p>
          {(metric.formula || metric.denominator || metric.limitations) && (
            <div style={styles.metaBlock}>
              {metric.formula && (
                <p style={styles.tipMeta}>
                  <span style={styles.metaLabel}>Fórmula</span>
                  {metric.formula}
                </p>
              )}
              {metric.denominator && (
                <p style={styles.tipMeta}>
                  <span style={styles.metaLabel}>Denominador</span>
                  {metric.denominator}
                </p>
              )}
              {metric.limitations && (
                <p style={styles.tipMeta}>
                  <span style={styles.metaLabel}>Límite</span>
                  {metric.limitations}
                </p>
              )}
            </div>
          )}
        </div>,
        document.body,
      )
    : null;

  return (
    <span style={styles.wrap}>
      <button
        ref={btnRef}
        type="button"
        style={{ ...styles.trigger, ...(size === "md" ? styles.triggerMd : {}) }}
        aria-label={`Más información: ${metric.label}`}
        aria-expanded={open}
        aria-describedby={open ? tipId : undefined}
        onClick={(e) => {
          e.preventDefault();
          e.stopPropagation();
          clearCloseTimer();
          if (open) closeTip();
          else setOpen(true);
        }}
        onMouseEnter={openTip}
        onMouseLeave={scheduleClose}
        onFocus={openTip}
        onBlur={(e) => {
          if (!tipRef.current?.contains(e.relatedTarget as Node)) scheduleClose();
        }}
      >
        ⓘ
      </button>
      {tip}
    </span>
  );
}

const styles: Record<string, React.CSSProperties> = {
  wrap: {
    position: "relative",
    display: "inline-flex",
    verticalAlign: "middle",
    marginLeft: 4,
    // Isolate from parent textTransform / opacity on KPI labels
    textTransform: "none",
    opacity: 1,
    letterSpacing: "normal",
  },
  trigger: {
    border: "none",
    background: "transparent",
    color: "currentColor",
    opacity: 0.55,
    cursor: "pointer",
    fontSize: 12,
    lineHeight: 1,
    padding: 2,
    fontFamily: theme.font,
    textTransform: "none",
  },
  triggerMd: { fontSize: 14 },
  tip: {
    position: "fixed",
    zIndex: 10000,
    width: TIP_WIDTH,
    maxWidth: "calc(100vw - 24px)",
    boxSizing: "border-box",
    background: theme.white,
    border: `1px solid ${theme.gray300}`,
    borderRadius: 10,
    padding: "12px 14px",
    boxShadow: "0 10px 28px rgba(24, 27, 26, 0.18), 0 2px 6px rgba(24, 27, 26, 0.08)",
    fontFamily: theme.font,
    fontSize: 12,
    lineHeight: 1.45,
    color: theme.black,
    textAlign: "left",
    textTransform: "none",
    letterSpacing: "normal",
    opacity: 1,
    pointerEvents: "auto",
  },
  tipTitle: {
    display: "block",
    marginBottom: 6,
    color: theme.green400,
    fontSize: 13,
    fontWeight: 700,
    lineHeight: 1.3,
    textTransform: "none",
  },
  tipP: {
    margin: "0 0 8px",
    fontSize: 12,
    fontWeight: 400,
    color: theme.black,
    textTransform: "none",
  },
  metaBlock: {
    marginTop: 4,
    paddingTop: 8,
    borderTop: `1px solid ${theme.gray300}`,
    display: "grid",
    gap: 6,
  },
  tipMeta: {
    margin: 0,
    fontSize: 11,
    lineHeight: 1.4,
    color: "#3d4441",
    textTransform: "none",
  },
  metaLabel: {
    display: "block",
    fontSize: 10,
    fontWeight: 700,
    letterSpacing: "0.04em",
    textTransform: "uppercase",
    color: theme.green400,
    opacity: 0.7,
    marginBottom: 2,
  },
};
