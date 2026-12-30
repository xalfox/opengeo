type Props = {
  children: string;
};

export function EmptyState({ children }: Props) {
  return <p className="empty-state">{children}</p>;
}
