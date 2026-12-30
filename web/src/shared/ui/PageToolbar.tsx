import type { ReactNode } from "react";

type Props = {
  children: ReactNode;
};

export function PageToolbar({ children }: Props) {
  return <div className="page-toolbar">{children}</div>;
}
