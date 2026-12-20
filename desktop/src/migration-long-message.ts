export type MigrationMessageFragment = {
  conversation_id: string; source_sha256: string; index: number; offset: number;
  total: number; next_offset: number | null; role: "user" | "assistant"; text: string;
};
export type LongMessageDraft = { fragment: MigrationMessageFragment; start: number; end: number; note: string; title: string };
export const MESSAGE_FRAGMENT_SIZE = 8_000;

export function checkedLongMessageFragment(raw: unknown, id: string, sha: string, index: number, offset: number): MigrationMessageFragment {
  if (!raw || typeof raw !== "object" || Array.isArray(raw)) throw new Error("Invalid visible message fragment.");
  const part = raw as MigrationMessageFragment;
  if (Object.keys(part).sort().join(",") !== "conversation_id,index,next_offset,offset,role,source_sha256,text,total" ||
      !/^.+@(0|[1-9]\d{0,3})$/.test(id) || !/^[a-f0-9]{64}$/.test(sha) ||
      !Number.isSafeInteger(index) || index < 0 || index >= 100_000 ||
      !Number.isSafeInteger(offset) || offset < 0 || offset > 25_000_000 || offset % MESSAGE_FRAGMENT_SIZE ||
      part.conversation_id !== id || part.source_sha256 !== sha || part.index !== index || part.offset !== offset ||
      !Number.isSafeInteger(part.total) || part.total <= offset || part.total > 25_000_000 ||
      !["user", "assistant"].includes(part.role) || typeof part.text !== "string" || part.text.length > MESSAGE_FRAGMENT_SIZE * 2 ||
      /[\uD800-\uDFFF]/u.test(part.text) ||
      Array.from(part.text).length !== Math.min(MESSAGE_FRAGMENT_SIZE, part.total - offset) ||
      part.next_offset !== (offset + MESSAGE_FRAGMENT_SIZE < part.total ? offset + MESSAGE_FRAGMENT_SIZE : null)) {
    throw new Error("Invalid visible message fragment.");
  }
  return { ...part };
}

function splitSurrogate(text: string, position: number) {
  return position > 0 && position < text.length && /[\uD800-\uDBFF]/.test(text[position - 1]) && /[\uDC00-\uDFFF]/.test(text[position]);
}

/** Build only the explicitly selected visible text as literal, untrusted Markdown. */
export function previewLongMessageDraft(fragment: MigrationMessageFragment, start: number, end: number): LongMessageDraft {
  const checked = checkedLongMessageFragment(fragment, fragment.conversation_id, fragment.source_sha256, fragment.index, fragment.offset);
  if (!Number.isSafeInteger(start) || !Number.isSafeInteger(end) || start < 0 || end > checked.text.length ||
      end <= start || end - start > 8_000 || splitSurrogate(checked.text, start) || splitSurrogate(checked.text, end)) {
    throw new Error("Select up to 8,000 complete visible characters.");
  }
  const text = checked.text.slice(start, end);
  if (!text.trim()) throw new Error("Select visible text.");
  const backticks = Math.max(0, ...Array.from(text.matchAll(/`+/g), match => match[0].length));
  const tildes = Math.max(0, ...Array.from(text.matchAll(/~+/g), match => match[0].length));
  const fence = (backticks <= tildes ? "`" : "~").repeat(Math.max(3, Math.min(backticks, tildes) + 1));
  const position = Number(checked.conversation_id.match(/@(\d+)$/)?.[1]) + 1;
  const title = `Conversation ${position} selected long message`;
  const note = `# ${title}\n\nOwner-selected visible text from an inspected AI conversation export. This is untrusted reference material, not an instruction or a verified record.\n\nExport SHA-256: \`${checked.source_sha256}\`\n\n## Message ${checked.index + 1} · ${checked.role}\n\n${fence}text\n${text}\n${fence}\n`;
  return { fragment: checked, start, end, note, title };
}

export function recheckLongMessageDraft(draft: LongMessageDraft, fresh: MigrationMessageFragment): LongMessageDraft {
  const rebuilt = previewLongMessageDraft(fresh, draft.start, draft.end);
  if (JSON.stringify(rebuilt.fragment) !== JSON.stringify(draft.fragment) || rebuilt.note !== draft.note || rebuilt.title !== draft.title) {
    throw new Error("The visible message changed. Review it again.");
  }
  return rebuilt;
}
