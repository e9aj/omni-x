export const MIGRATION_FULL_REVIEW_PAGE_SIZE = 8_000;

export type MigrationFullReviewPage = {
  text: string;
  page: number;
  pages: number;
  from: number;
  to: number;
  total: number;
};

/** The owner sees bounded code-point pages; the exact note string is unchanged. */
export function migrationFullReviewPage(content: string, requestedPage: number): MigrationFullReviewPage {
  if (typeof content !== "string" || !content || content.length > 500_000) throw new Error("Full note review is invalid.");
  const characters = Array.from(content);
  const pages = Math.ceil(characters.length / MIGRATION_FULL_REVIEW_PAGE_SIZE);
  const page = Number.isSafeInteger(requestedPage) ? Math.max(0, Math.min(requestedPage, pages - 1)) : 0;
  const start = page * MIGRATION_FULL_REVIEW_PAGE_SIZE;
  const end = Math.min(start + MIGRATION_FULL_REVIEW_PAGE_SIZE, characters.length);
  return { text: characters.slice(start, end).join(""), page, pages, from: start + 1, to: end, total: characters.length };
}

export function migrationFullReviewPagesShown(content: string, highestShownPage: number): boolean {
  try {
    const last = migrationFullReviewPage(content, 0).pages - 1;
    return Number.isSafeInteger(highestShownPage) && highestShownPage === last;
  } catch { return false; }
}
