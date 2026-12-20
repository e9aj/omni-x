// Goal-only checks are loaded when the Task Queue opens.
export { goalLegacyResultCanBeLinked, goalPreviewEvidenceIssueMatches } from "./goal-preview-integrity";
export {
  goalDependencyRemovalReceiptMatches, goalPrerequisiteReceiptMatches,
  goalPrerequisiteTargets, goalRemovableDependencies,
} from "./goal-prerequisite-review";
