export type LocalSkillFileReview = {
  exactSource: string;
  name: string;
  description: string;
  instructions: string;
};

/** Only the instruction-only format produced by OMNI-X can enter this draft flow. */
export function reviewLocalSkillFile(raw: string): LocalSkillFileReview {
  if (new TextEncoder().encode(raw).byteLength > 20_000) throw new Error("SKILL.md must be 20 KB or smaller.");
  const match = /^---\r?\nname: ([a-z0-9]+(?:-[a-z0-9]+)*)\r?\ndescription: ([^\r\n]+)\r?\n---\r?\n\r?\n([\s\S]+)$/.exec(raw);
  if (!match) throw new Error("Choose an instruction-only SKILL.md with name and description fields. Packages with other metadata require separate review.");
  const [, name, description, body] = match;
  const instructions = body.trim();
  if (name.length > 64 || !description.trim() || description.length > 200 || /[\u0000-\u001f\u007f]/.test(description) || !instructions || instructions.length > 15_000 || instructions.includes("\x00")) {
    throw new Error("SKILL.md contains invalid or oversized draft fields.");
  }
  return { exactSource: raw, name, description: description.trim(), instructions };
}

export function confirmLocalSkillFile(review: LocalSkillFileReview, raw: string): LocalSkillFileReview {
  if (raw !== review.exactSource) throw new Error("SKILL.md changed after review. Review the file again.");
  const checked = reviewLocalSkillFile(raw);
  if (checked.name !== review.name || checked.description !== review.description || checked.instructions !== review.instructions) {
    throw new Error("SKILL.md changed after review. Review the file again.");
  }
  return checked;
}
