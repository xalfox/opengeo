export const UNCLUSTERED_ID = "";
export const UNCLUSTERED_LABEL = "Sin cluster";

export function formatClusterLabel(
  id: string | null | undefined,
  label?: string | null,
): string {
  if (!id) return UNCLUSTERED_LABEL;
  return label?.trim() || id;
}

export function isVirtualCluster(c: { virtual?: boolean; id?: string }): boolean {
  return Boolean(c.virtual) || c.id === UNCLUSTERED_ID;
}
