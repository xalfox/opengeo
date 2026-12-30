import type { ButtonHTMLAttributes, ReactNode } from "react";

type Variant = "primary" | "secondary" | "ghost" | "danger";

type Props = ButtonHTMLAttributes<HTMLButtonElement> & {
  variant?: Variant;
  children: ReactNode;
};

export function buttonClass(variant: Variant = "secondary", extra?: string) {
  return ["btn", `btn-${variant}`, extra].filter(Boolean).join(" ");
}

export function Button({ variant = "secondary", className, type = "button", children, ...rest }: Props) {
  return (
    <button type={type} className={buttonClass(variant, className)} {...rest}>
      {children}
    </button>
  );
}
