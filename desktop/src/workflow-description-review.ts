type Payload = { prompt?: string; operation?: string; text?: string; source_step?: string; find?: string; replace?: string };
export type DescriptionNode = { id: string; action: "agent" | "text"; depends_on: string[]; payload: Payload };
export type ReviewedDescriptionDraft = { source: string; name: string; definition: { nodes: DescriptionNode[] } };

function instructionsFromSource(source: string): string[] {
  if (typeof source !== "string" || !source.trim() || source.length > 10_000) throw new Error("Review 1–10,000 characters of workflow instructions.");
  const instructions = source.split(/\r\n|[\n\r\v\f\x1c-\x1e\x85\u2028\u2029]/)
    .map((line) => line.trim().replace(/^(?:[-*•]\s+|\d{1,2}[.)]\s+)/, "").trim()).filter(Boolean);
  if (instructions.length < 1 || instructions.length > 12 || instructions.some((line) => line.length > 3_000)) throw new Error("Review 1–12 bounded instructions before using this draft.");
  return instructions;
}

function quoted(value: string): string {
  let parsed: unknown;
  try { parsed = JSON.parse(value); } catch { throw new Error("Local text commands require valid JSON quoted strings."); }
  if (typeof parsed !== "string" || parsed.length > 10_000 ||
      Array.from(parsed).some((char) => { const code = char.codePointAt(0)!; return code >= 0xd800 && code <= 0xdfff; })) {
    throw new Error("Local text values must be valid bounded strings.");
  }
  return parsed;
}

/** Independently reproduce the bounded mapping before accepting the backend draft. */
export function descriptionNodes(source: string): DescriptionNode[] {
  return instructionsFromSource(source).map((line, index) => {
    const previous = index ? `step-${index}` : undefined;
    const node: DescriptionNode = { id: `step-${index + 1}`, action: "agent", depends_on: previous ? [previous] : [], payload: { prompt: line } };
    const literal = /^local text:\s*("(?:[^"\\]|\\.)*")$/i.exec(line);
    const operation = /^(trim|uppercase|lowercase) previous output\.?$/i.exec(line);
    const replacement = /^replace\s+("(?:[^"\\]|\\.)*")\s+with\s+("(?:[^"\\]|\\.)*")\s+in previous output\.?$/i.exec(line);
    if (literal) return { ...node, action: "text", payload: { operation: "literal", text: quoted(literal[1]) } };
    if (operation || replacement) {
      if (!previous) throw new Error("A local transform requires a preceding step.");
      if (operation) return { ...node, action: "text", payload: { operation: operation[1].toLowerCase(), source_step: previous } };
      const find = quoted(replacement![1]), replace = quoted(replacement![2]);
      if (!find) throw new Error("Local replacement search text cannot be empty.");
      return { ...node, action: "text", payload: { operation: "replace", source_step: previous, find, replace } };
    }
    if (/^(?:local text\b|(?:trim|uppercase|lowercase) previous\b|replace\b)/i.test(line)) {
      throw new Error("Invalid local text command. Use the displayed syntax.");
    }
    return node;
  });
}

function sameRecord(value: unknown, expected: Record<string, unknown>): boolean {
  if (!value || typeof value !== "object" || Array.isArray(value)) return false;
  const record = value as Record<string, unknown>;
  return Object.keys(record).sort().join() === Object.keys(expected).sort().join() &&
    Object.keys(expected).every((key) => JSON.stringify(record[key]) === JSON.stringify(expected[key]));
}

export function reviewDescriptionDraft(source: string, value: unknown): ReviewedDescriptionDraft {
  const nodes = descriptionNodes(source);
  if (!value || typeof value !== "object" || Array.isArray(value)) throw new Error("Workflow draft response was invalid.");
  const draft = value as Record<string, unknown>;
  if (Object.keys(draft).sort().join() !== "definition,name" || draft.name !== "Instruction workflow draft" ||
      !draft.definition || typeof draft.definition !== "object" || Array.isArray(draft.definition)) throw new Error("Workflow draft response was invalid.");
  const definition = draft.definition as Record<string, unknown>;
  if (Object.keys(definition).join() !== "nodes" || !Array.isArray(definition.nodes) || definition.nodes.length !== nodes.length) {
    throw new Error("Workflow draft response was invalid.");
  }
  definition.nodes.forEach((value: unknown, index: number) => {
    const expected = nodes[index];
    if (!value || typeof value !== "object" || Array.isArray(value)) throw new Error("Workflow draft response was invalid.");
    const node = value as Record<string, unknown>;
    if (Object.keys(node).sort().join() !== "action,depends_on,id,payload" || node.id !== expected.id ||
        node.action !== expected.action || JSON.stringify(node.depends_on) !== JSON.stringify(expected.depends_on) ||
        !sameRecord(node.payload, expected.payload)) throw new Error("Workflow draft response was invalid.");
  });
  return { source, name: "Instruction workflow draft", definition: { nodes } };
}

export function useReviewedDescriptionDraft(review: ReviewedDescriptionDraft, currentSource: string): ReviewedDescriptionDraft {
  if (review.source !== currentSource) throw new Error("Workflow instructions changed. Review the draft again.");
  const checked = reviewDescriptionDraft(currentSource, { name: review.name, definition: review.definition });
  if (JSON.stringify(checked) !== JSON.stringify(review)) throw new Error("Workflow draft changed. Review it again.");
  return checked;
}
