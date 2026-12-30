/** Human-readable prompt label: prefer query text, fall back to id. */
export function formatPromptLabel(item: {
  prompt_id: string;
  text?: string | null;
}): string {
  const t = item.text?.trim();
  return t || item.prompt_id;
}
