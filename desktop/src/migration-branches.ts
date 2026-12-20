export type MigrationBranch = { branch_id: string; message_count: number; import_truncated: boolean };
export type BranchContext = { conversation_id: string; source_sha256: string };
export type BranchPreview = BranchContext & MigrationBranch & { content: string; content_sha256: string };
const digest = /^[a-f0-9]{64}$/;

function record(raw: unknown): raw is Record<string, unknown> {
  return !!raw && typeof raw === "object" && !Array.isArray(raw);
}
function branch(raw: unknown): raw is MigrationBranch {
  if (!record(raw)) return false;
  return typeof raw.branch_id === "string" && digest.test(raw.branch_id) &&
    Number.isSafeInteger(raw.message_count) && (raw.message_count as number) >= 1 &&
    (raw.message_count as number) <= 100 && typeof raw.import_truncated === "boolean";
}
function context(raw: Record<string, unknown>, expected: BranchContext) {
  return raw.conversation_id === expected.conversation_id && raw.source_sha256 === expected.source_sha256;
}
export function parseMigrationBranches(raw: unknown, expected: BranchContext): MigrationBranch[] {
  if (!record(raw) || !context(raw, expected) || !Array.isArray(raw.branches) || raw.branches.length > 15 ||
      !raw.branches.every(branch) || new Set(raw.branches.map(item => item.branch_id)).size !== raw.branches.length) {
    throw new Error("Invalid branch list.");
  }
  return raw.branches;
}
export async function parseMigrationBranchPreview(raw: unknown, expected: BranchContext, selected: MigrationBranch): Promise<BranchPreview> {
  if (!record(raw) || !context(raw, expected) || !branch(raw)) throw new Error("Invalid branch preview.");
  const value = raw as BranchPreview;
  if (value.branch_id !== selected.branch_id || value.message_count !== selected.message_count ||
      value.import_truncated !== selected.import_truncated || typeof value.content !== "string" ||
      !value.content.length || value.content.length > 500_000 || !digest.test(value.content_sha256) || !globalThis.crypto?.subtle) {
    throw new Error("Invalid branch preview.");
  }
  const hash = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(value.content));
  const actual = Array.from(new Uint8Array(hash), byte => byte.toString(16).padStart(2, "0")).join("");
  if (actual !== value.content_sha256) throw new Error("Branch preview changed.");
  return value;
}
