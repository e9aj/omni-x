import { migrationExcerptMatches, previewMigrationExcerptRanges, type MigrationExcerpt, type MigrationExcerptSource } from "./migration-excerpt";
import { parseMigrationVisibleMessages } from "./migration-redacted-draft";

/** Select complete visible messages using the importer's existing exact excerpt contract. */
export function previewMigrationMessages(source: MigrationExcerptSource, indices: number[]): MigrationExcerpt {
  const normalised = { ...source, content: source.content.replace(/\r\n?/g, "\n") };
  const { messages } = parseMigrationVisibleMessages(normalised);
  if (!Array.isArray(indices) || !indices.length || indices.length > 10 ||
      indices.some((index) => !Number.isSafeInteger(index) || index < 0 || index >= messages.length) ||
      new Set(indices).size !== indices.length) throw new Error("Choose one to ten distinct visible messages.");
  const ranges = [...indices].sort((a, b) => a - b).map((index) => ({ start: messages[index].start, end: messages[index].end }));
  return previewMigrationExcerptRanges(normalised, ranges);
}

export function reviewedMigrationMessages(preview: MigrationExcerpt, source: MigrationExcerptSource, indices: number[]): MigrationExcerpt {
  const fresh = previewMigrationMessages(source, indices);
  if (!migrationExcerptMatches(preview, fresh.source, fresh.start, fresh.end) ||
      JSON.stringify(preview.ranges ?? [{ start: preview.start, end: preview.end }]) !==
        JSON.stringify(fresh.ranges ?? [{ start: fresh.start, end: fresh.end }])) {
    throw new Error("The selected messages changed. Preview them again.");
  }
  return fresh;
}
