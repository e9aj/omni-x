export type MigrationDifference = {
  originalStart: number; originalEnd: number; existingStart: number; existingEnd: number; coarse: boolean;
};

/** Compare literal lines with bounded work. Positions are zero-based and end-exclusive. */
export function migrationRecoveryDifferences(original: string, existing: string): MigrationDifference[] {
  if (typeof original !== "string" || typeof existing !== "string" ||
      original.length > 500_000 || existing.length > 500_000) throw new Error("The notes exceed the local comparison limit.");
  const a = original.split("\n"), b = existing.split("\n");
  let start = 0, endA = a.length, endB = b.length;
  while (start < endA && start < endB && a[start] === b[start]) start++;
  while (endA > start && endB > start && a[endA - 1] === b[endB - 1]) { endA--; endB--; }
  if (start === endA && start === endB) return [];
  const coarse = (): MigrationDifference[] => [{
    originalStart: start, originalEnd: endA, existingStart: start, existingEnd: endB, coarse: true,
  }];
  const n = endA - start, m = endB - start, width = m + 1;
  if ((n + 1) * width > 250_000) return coarse();
  const lengths = new Uint16Array((n + 1) * width);
  for (let i = n - 1; i >= 0; i--) for (let j = m - 1; j >= 0; j--) {
    lengths[i * width + j] = a[start + i] === b[start + j] ? 1 + lengths[(i + 1) * width + j + 1]
      : Math.max(lengths[(i + 1) * width + j], lengths[i * width + j + 1]);
  }
  const changes: MigrationDifference[] = [];
  let i = 0, j = 0, open: MigrationDifference | undefined;
  const flush = () => { if (open) { changes.push(open); open = undefined; } };
  while (i < n || j < m) {
    if (i < n && j < m && a[start + i] === b[start + j]) { flush(); i++; j++; continue; }
    if (!open) open = { originalStart: start + i, originalEnd: start + i,
      existingStart: start + j, existingEnd: start + j, coarse: false };
    if (i < n && (j === m || lengths[(i + 1) * width + j] >= lengths[i * width + j + 1])) {
      i++; open.originalEnd = start + i;
    } else { j++; open.existingEnd = start + j; }
    if (changes.length >= 200) return coarse();
  }
  flush();
  return changes.length > 200 ? coarse() : changes;
}

/** Bound each displayed excerpt; the full verified notes remain available separately. */
export function migrationDifferenceExcerpt(text: string, start: number, end: number): { text: string; truncated: boolean } {
  if (typeof text !== "string" || text.length > 500_000 || !Number.isSafeInteger(start) ||
      !Number.isSafeInteger(end) || start < 0 || end < start) throw new Error("Invalid comparison range.");
  const lines = text.split("\n");
  if (end > lines.length) throw new Error("Invalid comparison range.");
  const excerpt = lines.slice(start, end).join("\n");
  return { text: excerpt.slice(0, 4000), truncated: excerpt.length > 4000 };
}

/** Page the complete changed range without splitting UTF-16 surrogate pairs. */
export function migrationDifferencePage(text: string, start: number, end: number, page: number): {
  text: string; page: number; pages: number; start: number; end: number; characters: number;
} {
  if (typeof text !== "string" || text.length > 500_000 || !Number.isSafeInteger(start) ||
      !Number.isSafeInteger(end) || start < 0 || end < start || !Number.isSafeInteger(page) || page < 0) {
    throw new Error("Invalid comparison page.");
  }
  const lines = text.split("\n");
  if (end > lines.length) throw new Error("Invalid comparison range.");
  const excerpt = lines.slice(start, end).join("\n");
  const offsets = [0];
  for (let offset = 0; offset < excerpt.length;) {
    let next = Math.min(offset + 4000, excerpt.length);
    if (next < excerpt.length && /[\uD800-\uDBFF]/u.test(excerpt[next - 1]) && /[\uDC00-\uDFFF]/u.test(excerpt[next])) next--;
    offsets.push(next);
    offset = next;
  }
  const pages = Math.max(1, offsets.length - 1);
  if (page >= pages) throw new Error("Invalid comparison page.");
  const from = offsets[page] ?? 0, to = offsets[page + 1] ?? 0;
  return { text: excerpt.slice(from, to), page, pages, start: from, end: to, characters: excerpt.length };
}
