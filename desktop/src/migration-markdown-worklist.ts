import { validMigrationSourcePath } from "./migration-source-picker";

export type VerifiedMarkdownImport = {
  sourcePath: string; sourceSha256: string; noteSha256: string; destination: string; scope: "full" | "pages";
};
export type MarkdownWorklistItem = { path: string; verified?: VerifiedMarkdownImport };
const key = (path: string) => path.normalize("NFC").toLocaleLowerCase("en-US");

/** This list holds paths and verified receipts in the current view only. */
export function addMarkdownSource(items: MarkdownWorklistItem[], path: string): MarkdownWorklistItem[] {
  if (!validMigrationSourcePath(path, "markdown") || items.length >= 10 || items.some(item => key(item.path) === key(path))) return items;
  return [...items, { path }];
}

export function recordMarkdownImport(items: MarkdownWorklistItem[], receipt?: VerifiedMarkdownImport): MarkdownWorklistItem[] {
  if (!receipt || !validMigrationSourcePath(receipt.sourcePath, "markdown") ||
      !/^[a-f0-9]{64}$/.test(receipt.sourceSha256) || !/^[a-f0-9]{64}$/.test(receipt.noteSha256) ||
      !receipt.destination || receipt.destination.length > 400 || !["full", "pages"].includes(receipt.scope)) return items;
  return items.map(item => item.path === receipt.sourcePath ? { ...item, verified: receipt } : item);
}
