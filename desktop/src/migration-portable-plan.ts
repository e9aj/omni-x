import { validateMigrationSelectionPlan, type MigrationSelectionPlan } from "./migration-selection-plan.ts";
import { noteDigest } from "./migration-batch.ts";

export const MIGRATION_PORTABLE_PLAN_MAX_BYTES = 4096;
const FORMAT = "omnix-migration-selection";
const HASH = /^[a-f0-9]{64}$/;
type PortablePlan = { format: typeof FORMAT; version: 1; plan: MigrationSelectionPlan; sha256: string };

/** The digest detects corruption. It does not authenticate the sender. */
export async function encodeMigrationPortablePlan(input: unknown): Promise<string> {
  const plan = validateMigrationSelectionPlan(input);
  const envelope: PortablePlan = { format: FORMAT, version: 1, plan,
    sha256: await noteDigest(`${FORMAT}:1\n${JSON.stringify(plan)}`) };
  const text = JSON.stringify(envelope, null, 2);
  if (new TextEncoder().encode(text).length > MIGRATION_PORTABLE_PLAN_MAX_BYTES) throw new Error("Selection plan exceeds the file limit.");
  return text;
}

export async function decodeMigrationPortablePlan(bytes: Uint8Array): Promise<MigrationSelectionPlan> {
  if (!bytes.length || bytes.length > MIGRATION_PORTABLE_PLAN_MAX_BYTES) throw new Error("Selection plan file exceeds the size limit or is empty.");
  let value: unknown;
  try { value = JSON.parse(new TextDecoder("utf-8", { fatal: true }).decode(bytes)); }
  catch { throw new Error("Selection plan file must be valid UTF-8 JSON."); }
  if (!value || typeof value !== "object" || Array.isArray(value)) throw new Error("Invalid selection plan file.");
  const record = value as Record<string, unknown>;
  if (Object.keys(record).sort().join(",") !== "format,plan,sha256,version" || record.format !== FORMAT ||
      record.version !== 1 || typeof record.sha256 !== "string" || !HASH.test(record.sha256)) throw new Error("Unsupported selection plan file.");
  const plan = validateMigrationSelectionPlan(record.plan);
  if (await noteDigest(`${FORMAT}:1\n${JSON.stringify(plan)}`) !== record.sha256) throw new Error("Selection plan integrity could not be verified.");
  return plan;
}
