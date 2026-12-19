import { reviewLocalSkillFile } from "./skill-file-review";

export type PortableSkill = { name: string; manifestSha256: string; fileSha256: string; content: string };
const digestPattern = /^[a-f0-9]{64}$/;
const namePattern = /^[a-z0-9]+(?:-[a-z0-9]+)*$/;

async function sha256(text: string): Promise<string> {
  const hash = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(text));
  return Array.from(new Uint8Array(hash), (byte) => byte.toString(16).padStart(2, "0")).join("");
}

/** Accept only the exact, single-file instruction format supported by local draft import. */
export async function portableSkillSnapshot(value: unknown, name: string): Promise<PortableSkill> {
  if (!namePattern.test(name) || name.length > 64 || !value || typeof value !== "object") {
    throw new Error("The selected skill is unavailable.");
  }
  const item = value as { name?: unknown; sha256?: unknown; content?: unknown;
    external_skill_references?: unknown; manifest?: { version?: unknown; files?: unknown } };
  if (item.name !== name || typeof item.sha256 !== "string" || !digestPattern.test(item.sha256) ||
      typeof item.content !== "string" || item.content.length > 20_000 || !Array.isArray(item.external_skill_references) ||
      item.external_skill_references.length !== 0 || item.manifest?.version !== 1 ||
      !Array.isArray(item.manifest.files) || item.manifest.files.length !== 1) {
    throw new Error("Only reviewed instruction-only skills can be exported.");
  }
  const file = item.manifest.files[0] as { path?: unknown; type?: unknown; size?: unknown; mode?: unknown; sha256?: unknown };
  if (!file || file.path !== "SKILL.md" || file.type !== "file" ||
      typeof file.sha256 !== "string" || !digestPattern.test(file.sha256) ||
      !Number.isInteger(file.mode) || (file.mode as number) < 0 || (file.mode as number) > 0o7777 ||
      file.size !== new TextEncoder().encode(item.content).length || (file.size as number) > 20_000) {
    throw new Error("The skill file manifest is invalid.");
  }
  const review = reviewLocalSkillFile(item.content);
  if (review.name !== name || /^\s*(permissions|credentials|api_keys|dependencies|requires)\s*:/im.test(item.content)) {
    throw new Error("Skills with authority declarations require a separate package review.");
  }
  // The backend hashes the canonical, sorted manifest and the exact file bytes.
  const canonical = JSON.stringify({ files: [{ mode: file.mode, path: file.path, sha256: file.sha256,
    size: file.size, type: file.type }], version: 1 });
  if (await sha256(item.content) !== file.sha256 || await sha256(canonical) !== item.sha256) {
    throw new Error("The skill content does not match its manifest. Review it again.");
  }
  return { name, manifestSha256: item.sha256, fileSha256: file.sha256, content: item.content };
}

export function confirmPortableSkill(review: PortableSkill, current: PortableSkill): void {
  if (review.name !== current.name || review.manifestSha256 !== current.manifestSha256 ||
      review.fileSha256 !== current.fileSha256 || review.content !== current.content) {
    throw new Error("The skill changed. Prepare a new export review.");
  }
}
