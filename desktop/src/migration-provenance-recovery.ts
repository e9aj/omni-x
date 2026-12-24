/** Rebuild only the deterministic source footer when an unchanged export has moved.
 * Callers must verify the resulting full note against the saved SHA-256.
 */
export function rebindMigrationProvenance(content: string, inspectedPath: string, originalPath: string, source: string): string {
  const valid = (path: string) => typeof path === "string" && !!path && path === path.trim() &&
    path.length <= 400 && !/[\u0000-\u001f\u007f]/u.test(path);
  if (!valid(inspectedPath) || !valid(originalPath) || !/^[a-f0-9]{64}$/.test(source) ||
      typeof content !== "string" || content.length > 500_000) throw new Error("Invalid source provenance.");
  // Match Python json.dumps(..., ensure_ascii=True), including backticks.
  const quote = (value: string) => JSON.stringify(value).replace(/[\u007f-\uffff]/g,
    char => "\\u" + char.charCodeAt(0).toString(16).padStart(4, "0")).replaceAll("`", "\\u0060");
  const footer = (path: string) => `\n\n---\nSource export: \`${quote(path)}\`\nSource SHA-256: \`${source}\`\n`;
  const suffix = footer(inspectedPath);
  if (!content.endsWith(suffix)) throw new Error("The source provenance could not be verified.");
  const result = content.slice(0, -suffix.length) + footer(originalPath);
  if (result.length > 500_000) throw new Error("The recovered note exceeds the local limit.");
  return result;
}
