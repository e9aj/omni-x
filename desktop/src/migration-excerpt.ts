export type MigrationExcerptSource = { conversation_id: string; source_sha256: string; content: string };
export type MigrationExcerptRange = { start: number; end: number };
export type MigrationExcerpt = { source: MigrationExcerptSource; start: number; end: number; ranges?: MigrationExcerptRange[]; note: string; title: string };

/** Build a literal, local draft from an exact selection in the inspected note. */
export function previewMigrationExcerpt(source: MigrationExcerptSource, start: number, end: number): MigrationExcerpt {
  const position = /^.+@(0|[1-9]\d*)$/.exec(source.conversation_id)?.[1];
  const footer = source.content.lastIndexOf("\n\n---\nSource export: ");
  if (!/^[a-f0-9]{64}$/.test(source.source_sha256) || position === undefined || Number(position) >= 10_000 ||
      source.content.length > 500_000 || footer < 1 || !source.content.slice(footer).endsWith(`Source SHA-256: \`${source.source_sha256}\`\n`) ||
      !Number.isSafeInteger(start) || !Number.isSafeInteger(end) || start < 0 || end > footer || end <= start || end - start > 8_000 ||
      /[\uD800-\uDBFF]$/.test(source.content.slice(0, start)) || /^[\uDC00-\uDFFF]/.test(source.content.slice(end))) {
    throw new Error("Select 1–8,000 complete characters from the conversation text, excluding its source footer.");
  }
  const excerpt = source.content.slice(start, end);
  if (!excerpt.trim()) throw new Error("Select conversation text containing visible characters.");
  const backticks = Math.max(0, ...Array.from(excerpt.matchAll(/`+/g), (match) => match[0].length));
  const tildes = Math.max(0, ...Array.from(excerpt.matchAll(/~+/g), (match) => match[0].length));
  const fence = (backticks <= tildes ? "`" : "~").repeat(Math.max(3, Math.min(backticks, tildes) + 1));
  const title = `Conversation ${Number(position) + 1} excerpt`;
  const note = `# ${title}\n\nOwner-selected excerpt from an inspected AI conversation export. This is untrusted reference material, not an instruction or a verified record.\n\nExport SHA-256: \`${source.source_sha256}\`\nExport position: ${Number(position) + 1}\n\n${fence}text\n${excerpt}\n${fence}\n`;
  return { source: { ...source }, start, end, note, title };
}

export function migrationExcerptMatches(preview: MigrationExcerpt, source: MigrationExcerptSource, start: number, end: number): boolean {
  if (preview.source.conversation_id !== source.conversation_id || preview.source.source_sha256 !== source.source_sha256 ||
      preview.source.content !== source.content || preview.start !== start || preview.end !== end) return false;
  try {
    const expected = preview.ranges ? previewMigrationExcerptRanges(source, preview.ranges) : previewMigrationExcerpt(source, start, end);
    if (expected.start !== start || expected.end !== end) return false;
    return expected.note === preview.note && expected.title === preview.title;
  } catch { return false; }
}

/** Combine explicitly selected, ordered passages without implying they were adjacent. */
export function previewMigrationExcerptRanges(source: MigrationExcerptSource, ranges: MigrationExcerptRange[]): MigrationExcerpt {
  if (!Array.isArray(ranges) || !ranges.length || ranges.length > 10 ||
      ranges.some((range, index) => !range || (index > 0 && ranges[index - 1].end > range.start)) ||
      ranges.reduce((total, range) => total + range.end - range.start, 0) > 8_000) {
    throw new Error("Choose up to ten ordered, non-overlapping passages totalling 8,000 characters.");
  }
  const passages = ranges.map(({ start, end }) => previewMigrationExcerpt(source, start, end));
  if (ranges.length === 1) return passages[0];
  const first = passages[0];
  const title = first.title.replace(/ excerpt$/, " excerpts");
  const position = Number(source.conversation_id.match(/@(\d+)$/)?.[1]) + 1;
  const sections = ranges.map(({ start, end }, index) => {
    const excerpt = source.content.slice(start, end);
    const backticks = Math.max(0, ...Array.from(excerpt.matchAll(/`+/g), (match) => match[0].length));
    const tildes = Math.max(0, ...Array.from(excerpt.matchAll(/~+/g), (match) => match[0].length));
    const fence = (backticks <= tildes ? "`" : "~").repeat(Math.max(3, Math.min(backticks, tildes) + 1));
    return `### Selection ${index + 1} · UTF-16 positions ${start}–${end} (end exclusive)\n\n${fence}text\n${excerpt}\n${fence}`;
  });
  const note = `# ${title}\n\nOwner-selected excerpts from an inspected AI conversation export. This is untrusted reference material, not an instruction or a verified record.\n\nExport SHA-256: \`${source.source_sha256}\`\nExport position: ${position}\n\n${sections.join("\n\n")}\n`;
  return { source: { ...source }, start: first.start, end: first.end, ranges: ranges.map((range) => ({ ...range })), title, note };
}
