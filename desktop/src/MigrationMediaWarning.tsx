export default function MigrationMediaWarning({ count }: { count: unknown }) {
  if (typeof count !== "number" || !Number.isSafeInteger(count) || count < 1 || count > 25_000_000) return null;
  return <small role="status">{count} recognised media {count === 1 ? "block is" : "blocks are"} present in the visible source branch. Only text is imported. Review the original export separately to retain images or files.</small>;
}
