import { confirmPortableSkill, portableSkillSnapshot, type PortableSkill } from "./portable-skill";
import { confirmLocalSkillFile, reviewLocalSkillFile, type LocalSkillFileReview } from "./skill-file-review";
import type { SkillRevisionSnapshot } from "./skill-revision-comparison";

export type ImportedSkillRevision = {
  saved: PortableSkill; source: SkillRevisionSnapshot; imported: LocalSkillFileReview;
};

/** Compare a selected file with the exact current, instruction-only saved package. */
export async function prepareImportedSkillRevision(value: unknown, imported: LocalSkillFileReview): Promise<ImportedSkillRevision> {
  const checked = confirmLocalSkillFile(imported, imported.exactSource);
  const saved = await portableSkillSnapshot(value, checked.name);
  const original = reviewLocalSkillFile(saved.content);
  return { saved, imported: checked, source: { name: saved.name, sha256: saved.manifestSha256,
    description: original.description, instructions: original.instructions } };
}

/** Re-read the saved package before staging. The backend rechecks the digest at creation. */
export async function confirmImportedSkillRevision(review: ImportedSkillRevision, value: unknown,
  imported: LocalSkillFileReview): Promise<ImportedSkillRevision> {
  const current = await prepareImportedSkillRevision(value, imported);
  confirmPortableSkill(review.saved, current.saved);
  if (review.imported.exactSource !== current.imported.exactSource ||
      review.imported.name !== current.imported.name || review.imported.description !== current.imported.description ||
      review.imported.instructions !== current.imported.instructions) throw new Error("The selected file changed. Review it again.");
  return current;
}
