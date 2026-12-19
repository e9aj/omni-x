export function parseMarkdownPages(value: string, pageCount: number): number[] | undefined {
  if (!Number.isSafeInteger(pageCount) || pageCount < 1 || !/^[\d,\s]+$/.test(value) || value.length > 100) return undefined;
  const parts = value.split(",").map((part) => part.trim());
  if (!parts.length || parts.length > 10 || parts.some((part) => !/^\d{1,3}$/.test(part))) return undefined;
  const pages = parts.map(Number);
  if (pages.some((page, index) => page < 1 || page > pageCount || (index > 0 && page <= pages[index - 1]))) return undefined;
  return pages;
}
