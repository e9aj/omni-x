import { confirmLocalSkillFile, type LocalSkillFileReview } from "./skill-file-review";

export type LocalSkillInstall = { source: LocalSkillFileReview; name: string; description: string; instructions: string; content: string };
export type InstalledSkill = { name: string; path: string; source: string; description: string;
  permissions: string[]; credentials: string[]; dependencies: string[]; enabled: boolean; installed: boolean };

const sensitive = /(?:-----BEGIN [A-Z ]*PRIVATE KEY-----|\b(?:api[_-]?key|access[_-]?token|refresh[_-]?token|client[_-]?secret|password)\b\s*[:=]\s*\S+|\bbearer\s+[A-Za-z0-9._~+/-]{12,}|\bsk-[A-Za-z0-9_-]{16,}|\bgh[pousr]_[A-Za-z0-9]{20,}|\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b)/iu;

/** Preview exactly the instruction-only file the existing draft creator will write. */
export function prepareLocalSkillInstall(source: LocalSkillFileReview, occupied: string[]): LocalSkillInstall {
  const checked = confirmLocalSkillFile(source, source.exactSource);
  if (occupied.includes(checked.name) || sensitive.test(checked.exactSource) || /^\s*(permissions|credentials|api_keys|dependencies|requires)\s*:/im.test(checked.exactSource) ||
      /[\u0000-\u0008\u000b\u000c\u000e-\u001f\u007f-\u009f\u200b-\u200f\u202a-\u202e\u2060-\u206f\ufeff]/u.test(checked.exactSource)) {
    throw new Error("Choose a new instruction-only skill without authority declarations, sensitive values or hidden controls.");
  }
  const { name, description } = checked;
  const instructions = checked.instructions.replace(/\r\n?|\n/g, "\n");
  return { source: checked, name, description, instructions,
    content: `---\nname: ${name}\ndescription: ${description}\n---\n\n${instructions}\n` };
}

export function reviewedLocalSkillInstall(preview: LocalSkillInstall, source: LocalSkillFileReview, occupied: string[]) {
  const fresh = prepareLocalSkillInstall(source, occupied);
  if (JSON.stringify(fresh) !== JSON.stringify(preview)) throw new Error("The selected file or skill catalogue changed. Preview it again.");
  return { name: fresh.name, description: fresh.description, instructions: fresh.instructions };
}

/** Verify exact readback and disabled state; matching content alone does not prove who created it. */
export function requireDisabledSkillReadback(preview: LocalSkillInstall, inspected: unknown, catalogue: unknown): InstalledSkill {
  const item = inspected as { name?: unknown; content?: unknown; manifest?: { version?: unknown; files?: unknown }; external_skill_references?: unknown };
  const skills = (catalogue as { skills?: unknown })?.skills;
  if (!item || item.name !== preview.name || item.content !== preview.content || item.manifest?.version !== 1 ||
      !Array.isArray(item.manifest.files) || item.manifest.files.length !== 1 || item.manifest.files[0]?.path !== "SKILL.md" ||
      item.manifest.files[0]?.type !== "file" || !Array.isArray(item.external_skill_references) || item.external_skill_references.length || !Array.isArray(skills)) {
    throw new Error("The exact local instruction file could not be verified.");
  }
  const skill = skills.find((entry: InstalledSkill) => entry && entry.name === preview.name);
  if (!skill || skill.source !== "omnix-custom" || skill.installed !== true || skill.enabled !== false ||
      typeof skill.path !== "string" || typeof skill.description !== "string" ||
      !Array.isArray(skill.permissions) || !Array.isArray(skill.credentials) || !Array.isArray(skill.dependencies) ||
      skill.permissions.length || skill.credentials.length || skill.dependencies.length) {
    throw new Error("A matching disabled local skill could not be confirmed.");
  }
  return skill as InstalledSkill;
}
