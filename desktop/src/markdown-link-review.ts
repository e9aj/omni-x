import { validateMigrationDestinations } from "./migration-destination-preflight";

export type LinkCandidate = { line: number; column: number; kind: "link" | "image"; target: string };
export const LINK_REVIEW_STATES = ["keep", "update", "unresolved"] as const;
export type LinkReviewState = typeof LINK_REVIEW_STATES[number];
export type LinkChoice = { index: number; state: LinkReviewState };
export type LinkPage = { source_sha256: string; offset: number; next_offset: number | null; preview: string };

/** Locate simple relative inline links in one displayed source page. This is not a Markdown parser. */
export function markdownLinkCandidates(page: LinkPage): { candidates: LinkCandidate[]; omitted: number } {
  if (!/^[a-f0-9]{64}$/.test(page.source_sha256) || !Number.isSafeInteger(page.offset) ||
      page.offset < 0 || page.offset % 8000 !== 0 || (page.next_offset !== null && page.next_offset !== page.offset + 8000) ||
      typeof page.preview !== "string" || page.preview.length > 16000) throw new Error("Invalid source page.");
  const lines = page.preview.split("\n");
  const candidates: LinkCandidate[] = [];
  let omitted = 0;
  for (let index = 0; index < lines.length; index++) {
    // A page boundary may split a line or link. Skip both uncertain edge lines.
    if ((page.offset > 0 && index === 0) || (page.next_offset !== null && index === lines.length - 1)) continue;
    const line = lines[index];
    const pattern = /(?<![!\\])(!?)\[[^\]\n]{0,200}\]\(([^()\s]{1,400})\)/g;
    for (const match of line.matchAll(pattern)) {
      const target = match[2];
      // Restrict to simple relative paths and anchors. Exclude URLs, absolute paths and encoded targets.
      if (!/^(?:[A-Za-z0-9_.-]+(?:\/[A-Za-z0-9_.-]+)*(?:#[A-Za-z0-9_-]+)?|#[A-Za-z0-9_-]+)$/.test(target) ||
          target.startsWith("/") || !target.startsWith("#") && target.split("#")[0].split("/").some(part => !part)) continue;
      if (candidates.length >= 40) { omitted++; continue; }
      candidates.push({ line: index + 1, column: (match.index ?? 0) + 1,
        kind: match[1] ? "image" : "link", target });
    }
  }
  return { candidates, omitted };
}

function escapeText(value: string): string {
  return value.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;")
    .replace(/([\\`*_{}\[\]()#+\-.!|])/g, "\\$1");
}

/** Prepare a local checklist of owner-reviewed candidates; no target is opened or rewritten. */
export function markdownLinkReviewDraft(page: LinkPage, destination: string, choices: LinkChoice[]): string {
  const { candidates, omitted } = markdownLinkCandidates(page);
  validateMigrationDestinations([destination]);
  if (!choices.length || choices.length > candidates.length ||
      new Set(choices.map(choice => choice.index)).size !== choices.length ||
      choices.some(choice => !Number.isSafeInteger(choice.index) || choice.index < 0 || choice.index >= candidates.length ||
        !LINK_REVIEW_STATES.includes(choice.state))) throw new Error("Choose valid review outcomes for at least one candidate.");
  const lines = ["# Markdown link review", "", `Source SHA-256: ${page.source_sha256}`,
    `Source page: ${page.offset / 8000 + 1}`, `Intended Brain destination: ${escapeText(destination)}`, "",
    "Local review checklist. Link targets were not opened or verified. Simple inline candidates may include code examples. Reference links, wiki links, URLs and page-boundary lines are excluded.",
    omitted ? `${omitted} additional candidates exceeded this page’s 40-item limit.` : "Only explicitly reviewed candidates are included.", ""];
  for (const choice of [...choices].sort((a, b) => a.index - b.index)) {
    const item = candidates[choice.index];
    lines.push(`- Page line ${item.line}, column ${item.column} · ${item.kind} · ${escapeText(item.target)} · ${choice.state}`);
  }
  return lines.join("\n") + "\n";
}
