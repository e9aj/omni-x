import type { UpdateManifest } from "./secure-update-review";
import { compareUpdateVersion, type UpdateVersionRelation } from "./update-version-comparison";

export type VerifiedUpdateRecord = { manifest: UpdateManifest; fingerprint: string };
export type UpdateReviewComparison = {
  sameKey: boolean;
  version: UpdateVersionRelation;
  sameArtifactBytes: boolean;
  sameArtifactName: boolean;
  conflictingVersion: boolean;
};

/** Compare locally verified records only. This cannot establish release freshness. */
export function compareVerifiedUpdates(reference: VerifiedUpdateRecord, candidate: VerifiedUpdateRecord): UpdateReviewComparison {
  const sameKey = reference.fingerprint === candidate.fingerprint;
  const version = compareUpdateVersion(candidate.manifest.version, reference.manifest.version);
  const sameArtifactBytes = reference.manifest.sha256 === candidate.manifest.sha256 &&
    reference.manifest.artifact_size === candidate.manifest.artifact_size;
  const sameArtifactName = reference.manifest.artifact_name === candidate.manifest.artifact_name;
  return { sameKey, version, sameArtifactBytes, sameArtifactName,
    conflictingVersion: sameKey && version === "same" && !sameArtifactBytes };
}
