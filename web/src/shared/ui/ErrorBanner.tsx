import { theme } from "../theme";

type Props = {
  message: string;
  onRetry?: () => void;
  retryLabel?: string;
};

/** Recoverable inline error with optional retry. */
export function ErrorBanner({ message, onRetry, retryLabel = "Reintentar" }: Props) {
  return (
    <div role="alert" style={styles.wrap}>
      <p style={styles.msg}>{message}</p>
      {onRetry && (
        <button type="button" style={styles.btn} onClick={onRetry}>
          {retryLabel}
        </button>
      )}
    </div>
  );
}

const styles: Record<string, React.CSSProperties> = {
  wrap: {
    display: "flex",
    flexWrap: "wrap",
    alignItems: "center",
    gap: 10,
    background: "#fdecea",
    border: "1px solid #f5c2c0",
    borderRadius: 10,
    padding: "10px 12px",
  },
  msg: { margin: 0, flex: 1, fontSize: 13, color: "#b00020" },
  btn: {
    border: `1px solid ${theme.gray300}`,
    background: theme.white,
    borderRadius: 8,
    padding: "6px 12px",
    cursor: "pointer",
    fontSize: 12,
    fontFamily: theme.font,
  },
};
