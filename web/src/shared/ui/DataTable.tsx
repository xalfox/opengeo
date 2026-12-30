import type { ReactNode } from "react";

type Props = {
  children: ReactNode;
  empty?: ReactNode;
};

/** Horizontal scroll + shared table density. Pass a `<table className="data-table">`. */
export function DataTable({ children, empty }: Props) {
  return (
    <div className="data-table-scroll">
      {children}
      {empty ? <div className="data-table-empty">{empty}</div> : null}
    </div>
  );
}
