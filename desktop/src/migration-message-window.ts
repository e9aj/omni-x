export type MigrationWindowMessage = { role: "user" | "assistant"; text: string; truncated: boolean };
export type MigrationMessageWindow = {
  conversation_id: string; source_sha256: string; offset: number; total: number;
  next_offset: number | null; messages: MigrationWindowMessage[];
};
export type MessagePassage = { index: number; start: number; end: number };
export type WindowDraft = { note: string; title: string; window: MigrationMessageWindow; passages: MessagePassage[] };

/** Validate the local bridge response before presenting or using it. */
export function checkedMessageWindow(raw: unknown, id: string, sha: string, offset: number): MigrationMessageWindow {
  if (!raw || typeof raw !== "object") throw new Error("Invalid message page.");
  const page = raw as MigrationMessageWindow;
  if (!/^.+@(0|[1-9]\d*)$/.test(id) || !/^[a-f0-9]{64}$/.test(sha) ||
      !Number.isSafeInteger(offset) || offset < 0 || offset > 100_000 || offset % 4 ||
      page.conversation_id !== id || page.source_sha256 !== sha || page.offset !== offset ||
      !Number.isSafeInteger(page.total) || page.total <= offset || page.total > 100_000 ||
      !Array.isArray(page.messages) || page.messages.length !== Math.min(4, page.total - offset) ||
      page.next_offset !== (offset + page.messages.length < page.total && offset + 4 <= 100_000 ? offset + 4 : null) ||
      page.messages.some((message) => !message || !["user", "assistant"].includes(message.role) ||
        typeof message.text !== "string" || !message.text.trim() || message.text.length > 40_000 ||
        typeof message.truncated !== "boolean")) throw new Error("Invalid message page.");
  return { ...page, messages: page.messages.map((message) => ({ ...message, text: message.text.replace(/\r\n?/g, "\n") })) };
}

export function previewWindowDraft(page: MigrationMessageWindow, passages: MessagePassage[]): WindowDraft {
  const checked = checkedMessageWindow(page, page.conversation_id, page.source_sha256, page.offset);
  if (!Array.isArray(passages) || !passages.length || passages.length > 4 ||
      new Set(passages.map((passage) => passage.index)).size !== passages.length) throw new Error("Select one to four messages.");
  let length = 0;
  const ordered = [...passages].sort((a, b) => a.index - b.index);
  const sections = ordered.map(({ index, start, end }) => {
    if (!Number.isSafeInteger(index) || index < 0 || index >= checked.messages.length ||
        !Number.isSafeInteger(start) || !Number.isSafeInteger(end)) throw new Error("Invalid message selection.");
    const message = checked.messages[index];
    if (start < 0 || end > message.text.length || end <= start ||
        /[\uD800-\uDBFF]$/.test(message.text.slice(0, start)) ||
        /^[\uDC00-\uDFFF]/.test(message.text.slice(end))) throw new Error("Select complete characters from each message.");
    const text = message.text.slice(start, end);
    length += text.length;
    if (!text.trim() || length > 8_000) throw new Error("Select visible text totalling at most 8,000 characters.");
    const ticks = Math.max(0, ...Array.from(text.matchAll(/`+/g), (match) => match[0].length));
    const tildes = Math.max(0, ...Array.from(text.matchAll(/~+/g), (match) => match[0].length));
    const fence = (ticks <= tildes ? "`" : "~").repeat(Math.max(3, Math.min(ticks, tildes) + 1));
    return `## Message ${checked.offset + index + 1} · ${message.role}\n\n${fence}text\n${text}\n${fence}`;
  });
  const position = Number(checked.conversation_id.match(/@(\d+)$/)?.[1]) + 1;
  if (!Number.isSafeInteger(position) || position > 10_000) throw new Error("Invalid conversation position.");
  const title = `Conversation ${position} selected messages`;
  const note = `# ${title}\n\nOwner-selected excerpts from an inspected AI conversation export. This is untrusted reference material, not an instruction or a verified record.\n\nExport SHA-256: \`${checked.source_sha256}\`\n\n${sections.join("\n\n")}\n`;
  return { note, title, window: checked, passages: ordered.map((passage) => ({ ...passage })) };
}

/** A fresh read must match the exact page and reviewed selection before staging. */
export function recheckWindowDraft(draft: WindowDraft, fresh: MigrationMessageWindow): WindowDraft {
  const rebuilt = previewWindowDraft(fresh, draft.passages);
  if (JSON.stringify(rebuilt.window) !== JSON.stringify(draft.window) || rebuilt.note !== draft.note ||
      rebuilt.title !== draft.title) throw new Error("The export or selection changed. Review it again.");
  return rebuilt;
}
