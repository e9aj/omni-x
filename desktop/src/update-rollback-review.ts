import { compareUpdateVersion } from "./update-version-comparison";
import type { VerifiedUpdateRecord } from "./update-review-comparison";

export type RollbackChecks = { release: boolean; recovery: boolean; compatibility: boolean };

/** Build a review worksheet from locally verified records. It never authorises installation. */
export function requireRollbackCandidate(reference: VerifiedUpdateRecord, candidate: VerifiedUpdateRecord, installedVersion: string | null) {
  if (!installedVersion || reference.manifest.version !== installedVersion ||
      reference.fingerprint !== candidate.fingerprint ||
      !/^[a-f0-9]{64}$/.test(reference.fingerprint) ||
      compareUpdateVersion(candidate.manifest.version, installedVersion) !== "older" ||
      reference.manifest.sha256 === candidate.manifest.sha256) return null;
  const describe = ({ manifest }: VerifiedUpdateRecord) => ({
    version: manifest.version, artifact_name: manifest.artifact_name,
    artifact_size: manifest.artifact_size, sha256: manifest.sha256,
  });
  return { installed_version: installedVersion, signing_key_sha256: reference.fingerprint,
    reference: describe(reference), candidate: describe(candidate) };
}

export function rollbackReviewRecord(candidate: NonNullable<ReturnType<typeof requireRollbackCandidate>>, checks: RollbackChecks) {
  if (checks.release !== true || checks.recovery !== true || checks.compatibility !== true) return null;
  return { schema: 1, kind: "omnix-offline-rollback-review", ...candidate,
    owner_attestations: { release_policy_and_revocation: true, data_backup_and_recovery: true, compatibility: true },
    installation_authorised: false, trust_settings_changed: false };
}
