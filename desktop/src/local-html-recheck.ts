import { parseLocalHtmlReview, type LocalHtmlReview } from "./local-html-review";

/** Compare two independently read snapshots of the same selected workspace file. */
export function compareLocalHtmlSnapshots(previous: LocalHtmlReview, response: unknown):
  { status: "unchanged" } | { status: "changed"; latest: LocalHtmlReview } {
  const before = parseLocalHtmlReview(previous);
  const latest = parseLocalHtmlReview(response);
  if (before.source_sha256 !== latest.source_sha256) return { status: "changed", latest };
  // A matching file digest must also produce the same bounded review.
  const content = (r: LocalHtmlReview) => JSON.stringify([
    r.source_bytes, r.text, r.text_limited, r.outline, r.outline_limited, r.forms, r.forms_limited,
  ]);
  if (content(before) !== content(latest)) throw new Error("The local HTML review is inconsistent.");
  return { status: "unchanged" };
}
