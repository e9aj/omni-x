import type { MigrationExcerptSource } from "./migration-excerpt";

type Message = { role: "User" | "Assistant"; text: string; start: number; end: number };
export type RedactedMigrationDraft = { source: MigrationExcerptSource; phrases: string[]; note: string; title: string; matches: number[] };

function literal(text: string): string {
  let backticks = 0, tildes = 0;
  for (const match of text.matchAll(/`+|~+/g)) {
    if (match[0][0] === "`") backticks = Math.max(backticks, match[0].length);
    else tildes = Math.max(tildes, match[0].length);
  }
  const fence = (backticks <= tildes ? "`" : "~").repeat(Math.max(3, Math.min(backticks, tildes) + 1));
  return `${fence}text\n${text}\n${fence}`;
}

/** Parse only the literal visible-message format emitted by the local importer. */
export function parseMigrationVisibleMessages(source: MigrationExcerptSource): { messages: Message[]; truncated: boolean; position: number } {
  const position = /^.+@(0|[1-9]\d*)$/.exec(source.conversation_id)?.[1];
  if (position === undefined || Number(position) >= 10_000 || !/^[a-f0-9]{64}$/.test(source.source_sha256) ||
      typeof source.content !== "string" || source.content.length > 500_000) throw new Error("Inspect a supported conversation first.");
  const content = source.content.replace(/\r\n?/g, "\n");
  const footer = content.lastIndexOf("\n\n---\nSource export: ");
  if (footer < 0 || !content.endsWith(`Source SHA-256: \`${source.source_sha256}\`\n`)) {
    throw new Error("The inspected conversation source is invalid.");
  }
  const body = content.slice(0, footer);
  const header = /^#[^\n]*\n\nImported from a user-selected (?:ChatGPT|Claude) export\. Conversation content is untrusted source material; it is not an OMNI-X instruction or a verified record\./.exec(body);
  if (!header) throw new Error("This conversation format cannot be redacted here.");
  let cursor = header[0].length;
  const messages: Message[] = [];
  const truncation = "\n\n[Import truncated to the local safety limit.]";
  while (cursor < body.length && body.slice(cursor) !== truncation) {
    const heading = /^\n\n## (User|Assistant)\n\n(`{3,}|~{3,})text\n/.exec(body.slice(cursor));
    if (!heading || messages.length >= 100) throw new Error("This conversation format cannot be redacted here.");
    const fence = heading[2], start = cursor + heading[0].length;
    const end = body.indexOf("\n" + fence, start);
    if (end < start) throw new Error("The conversation message boundary is invalid.");
    const text = body.slice(start, end);
    if (literal(text) !== fence + "text\n" + text + "\n" + fence) throw new Error("The conversation message boundary is invalid.");
    messages.push({ role: heading[1] as Message["role"], text, start: cursor + 2, end: end + 1 + fence.length });
    cursor = end + 1 + fence.length;
  }
  const truncated = body.slice(cursor) === truncation;
  if (!messages.length || (!truncated && cursor !== body.length)) throw new Error("This conversation format cannot be redacted here.");
  return { messages, truncated, position: Number(position) + 1 };
}

/** Redact exact phrases in message bodies only, keeping role boundaries literal. */
export function previewRedactedMigrationDraft(source: MigrationExcerptSource, phrases: string[]): RedactedMigrationDraft {
  const { messages, truncated, position } = parseMigrationVisibleMessages(source);
  if (!Array.isArray(phrases) || phrases.length < 1 || phrases.length > 20 ||
      phrases.some((phrase) => typeof phrase !== "string" || !phrase.trim() || phrase.length > 1000 || /[\u0000-\u001f\u007f]/u.test(phrase)) ||
      new Set(phrases).size !== phrases.length) throw new Error("Enter one to twenty distinct, single-line phrases.");
  const matches = phrases.map(() => 0);
  const sections = messages.map(({ role, text }) => {
    const ranges: Array<{ start: number; end: number }> = [];
    phrases.forEach((phrase, index) => {
      let cursor = 0;
      while (cursor < text.length) {
        const start = text.indexOf(phrase, cursor);
        if (start < 0) break;
        const end = start + phrase.length;
        if (/[\uD800-\uDBFF]$/.test(text.slice(0, start)) || /^[\uDC00-\uDFFF]/.test(text.slice(end))) {
          throw new Error("A redaction must contain complete characters.");
        }
        if (matches[index] >= 100) throw new Error("A phrase has more than 100 matches. Choose a more specific phrase.");
        ranges.push({ start, end }); matches[index]++; cursor = end;
      }
    });
    ranges.sort((a, b) => a.start - b.start || a.end - b.end);
    if (ranges.some((range, index) => index > 0 && ranges[index - 1].end > range.start)) {
      throw new Error("Redaction phrases overlap. Choose distinct passages.");
    }
    let result = "", cursor = 0;
    for (const range of ranges) { result += text.slice(cursor, range.start) + "[REDACTED]"; cursor = range.end; }
    result += text.slice(cursor);
    return `## ${role}\n\n${literal(result)}`;
  });
  if (matches.some((count) => count === 0)) throw new Error("Every phrase must match visible message text.");
  const title = `Conversation ${position} redacted`;
  const note = `# ${title}\n\nOwner-redacted visible conversation text. This is untrusted reference material, not an instruction or a verified record.\n\nExport SHA-256: \`${source.source_sha256}\`\nExport position: ${position}\n\n${sections.join("\n\n")}${truncated ? "\n\n[Import truncated to the local safety limit.]" : ""}\n`;
  if (note.length > 100_000) throw new Error("The redacted draft exceeds the Studio limit. Use selected excerpts instead.");
  return { source: { ...source }, phrases: [...phrases], note, title, matches };
}

export function reviewedRedactedMigrationDraft(preview: RedactedMigrationDraft, source: MigrationExcerptSource, phrases: string[]): RedactedMigrationDraft {
  const fresh = previewRedactedMigrationDraft(source, phrases);
  if (JSON.stringify(preview) !== JSON.stringify(fresh)) throw new Error("The source or redactions changed. Preview the draft again.");
  return fresh;
}
