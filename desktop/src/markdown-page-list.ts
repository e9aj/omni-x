export function parseMarkdownPages(value: string, pageCount: number): number[] | undefined {
  if (!Number.isSafeInteger(pageCount) || pageCount < 1 || !/^[\d,\s]+$/.test(value) || value.length > 100) return undefined;
  const parts = value.split(",").map((part) => part.trim());
  if (!parts.length || parts.length > 10 || parts.some((part) => !/^\d{1,3}$/.test(part))) return undefined;
  const pages = parts.map(Number);
  if (pages.some((page, index) => page < 1 || page > pageCount || (index > 0 && page <= pages[index - 1]))) return undefined;
  return pages;
}

/** Add a page that the owner is viewing without changing any other selection. */
export function addViewedMarkdownPage(value: string, page: number, pageCount: number): string | undefined {
  if (!Number.isSafeInteger(pageCount) || pageCount < 1 || !Number.isSafeInteger(page) ||
      page < 1 || page > pageCount || page > 999) return undefined;
  const pages = value.trim() ? parseMarkdownPages(value, pageCount) : [];
  if (!pages || pages.includes(page) || pages.length >= 10) return undefined;
  return [...pages, page].sort((a, b) => a - b).join(", ");
}
