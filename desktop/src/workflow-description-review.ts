export type ReviewedDescriptionDraft = {
  source: string;
  name: string;
  definition: { nodes: Array<{ id: string; action: "agent"; depends_on: string[]; payload: { prompt: string } }> };
};

function instructionsFromSource(source: string): string[] {
  if (typeof source !== "string" || !source.trim() || source.length > 10_000) throw new Error("Review 1–10,000 characters of workflow instructions.");
  const instructions = source.split(/\r\n|[\n\r\v\f\x1c-\x1e\x85\u2028\u2029]/).map((line) => line.trim().replace(/^(?:[-*•]\s+|\d{1,2}[.)]\s+)/, "").trim()).filter(Boolean);
  if (instructions.length < 1 || instructions.length > 12 || instructions.some((line) => line.length > 3_000)) throw new Error("Review 1–12 bounded instructions before using this draft.");
  return instructions;
}

/** Verify the backend's inert, sequential mapping before it can replace the editor. */
export function reviewDescriptionDraft(source: string, value: unknown): ReviewedDescriptionDraft {
  const instructions = instructionsFromSource(source);
  if (!value || typeof value !== "object" || Array.isArray(value)) throw new Error("Workflow draft response was invalid.");
  const draft = value as Record<string, unknown>;
  if (draft.name !== "Instruction workflow draft" || !draft.definition || typeof draft.definition !== "object" || Array.isArray(draft.definition)) throw new Error("Workflow draft response was invalid.");
  const definition = draft.definition as Record<string, unknown>;
  if (!Array.isArray(definition.nodes) || definition.nodes.length !== instructions.length || Object.keys(draft).sort().join() !== "definition,name" || Object.keys(definition).join() !== "nodes") throw new Error("Workflow draft response was invalid.");
  const nodes = definition.nodes.map((value: unknown, index: number) => {
    if (!value || typeof value !== "object" || Array.isArray(value)) throw new Error("Workflow draft response was invalid.");
    const node = value as Record<string, unknown>;
    const expectedId = `step-${index + 1}`;
    const dependencies = index ? [`step-${index}`] : [];
    if (Object.keys(node).sort().join() !== "action,depends_on,id,payload" || node.id !== expectedId || node.action !== "agent" ||
        !Array.isArray(node.depends_on) || JSON.stringify(node.depends_on) !== JSON.stringify(dependencies) ||
        !node.payload || typeof node.payload !== "object" || Array.isArray(node.payload) ||
        Object.keys(node.payload).join() !== "prompt" || (node.payload as Record<string, unknown>).prompt !== instructions[index]) throw new Error("Workflow draft response was invalid.");
    return { id: expectedId, action: "agent" as const, depends_on: dependencies, payload: { prompt: instructions[index] } };
  });
  return { source, name: "Instruction workflow draft", definition: { nodes } };
}

export function useReviewedDescriptionDraft(review: ReviewedDescriptionDraft, currentSource: string): ReviewedDescriptionDraft {
  if (review.source !== currentSource) throw new Error("Workflow instructions changed. Review the draft again.");
  const checked = reviewDescriptionDraft(currentSource, { name: review.name, definition: review.definition });
  if (JSON.stringify(checked) !== JSON.stringify(review)) throw new Error("Workflow draft changed. Review it again.");
  return checked;
}
