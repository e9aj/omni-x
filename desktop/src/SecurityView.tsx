import type { Dispatch, SetStateAction, FormEvent, RefObject } from "react";
import type { SecurityAssessment, SecurityFinding, SecurityNextAction, SecurityRemediationWorklist } from "./security-types";
import type { SecurityDirectoryReviewComparison, SecurityReviewComparison } from "./security-review-compare";
import type { SecuritySarifPreview } from "./security-sarif-preview";
import type { SecurityClosureReview } from "./security-closure-review";
import { securityAuditSummary } from "./security-audit-summary";
import { SavedAssessmentSarifExport } from "./SavedAssessmentSarifExport";
import { GuardianSelectedReport } from "./GuardianSelectedReport";
import { GuardianBrainReportRecovery } from "./GuardianBrainReportRecovery";
import { GuardianBanditImport } from "./GuardianBanditImport";
import GuardianLocalReportReview from "./GuardianLocalReportReview";
import { SecurityFixReview } from "./SecurityFixReview";
import { SecurityPlanReview } from "./SecurityPlanReview";
import { SecurityRiskReview } from "./SecurityRiskReview";
import { GuardianDependencyComparison } from "./GuardianDependencyComparison";
import { GuardianScopeCoverageReview } from "./GuardianScopeCoverage";
import { GuardianCoverageComparison } from "./GuardianCoverageComparison";
import { GuardianFindingComparison } from "./GuardianFindingComparison";
import { GuardianCarryForward } from "./GuardianCarryForward";
import { GuardianDraftScopeCopy } from "./GuardianDraftScopeCopy";
import GuardianAssessmentTimeline from "./GuardianAssessmentTimeline";
import GuardianClosureExceptions from "./GuardianClosureExceptions";
import GuardianReportHistory from "./GuardianReportHistory";
import GuardianFindingHistory from "./GuardianFindingHistory";
import GuardianFindingCorrection from "./GuardianFindingCorrection";
import { GuardianTaskDraft } from "./GuardianTaskDraft";
import GuardianWorklistTaskDraft from "./GuardianWorklistTaskDraft";
import { GuardianRetestNote } from "./GuardianRetestNote";
import GuardianRiskQueue from "./GuardianRiskQueue";
import GuardianRemediationQueue from "./GuardianRemediationQueue";
import { matchingManualFindings } from "./guardian-manual-finding-duplicates";

function ReviewRuleChanges({ rows }: { rows: SecurityReviewComparison["rule_deltas"] }) {
  if (rows == null) return <p className="muted">Per-rule counts are unavailable for this older saved review.</p>;
  if (rows.length === 0) return <p className="muted">Neither bounded review reported candidates.</p>;
  return <div><h5>Candidate counts by rule</h5><ul>{rows.map((row) => <li key={row.rule_id}>
    <code>{row.rule_id}</code> · saved {row.baseline} · current {row.current}
  </li>)}</ul><small>Counts compare rule matches, not individual findings or verified fixes.</small></div>;
}

type SecurityViewProps = {
  stageGuardianTask: (text: string) => boolean;
  acceptSecurityFindingRisk: (event: FormEvent<HTMLFormElement>, item: SecurityAssessment, finding: SecurityFinding) => Promise<void>;
  addSecurityFinding: (event: FormEvent<HTMLFormElement>) => Promise<void>;
  changeSecurityAssessmentState: (item: SecurityAssessment, state: SecurityAssessment["state"]) => Promise<void>;
  changeSecurityFindingState: (item: SecurityAssessment, finding: SecurityFinding, state: SecurityFinding["state"]) => Promise<void>;
  compareSecurityDependencyReview: (item: SecurityAssessment) => Promise<void>;
  compareSecurityDirectoryReview: (item: SecurityAssessment, kind: "source" | "secret") => Promise<void>;
  compareSecurityLockReview: (item: SecurityAssessment) => Promise<void>;
  compareSecurityReview: (item: SecurityAssessment, kind: "source" | "secret") => Promise<void>;
  compareSecuritySarif: (item: SecurityAssessment) => Promise<void>;
  createSecurityAssessment: (event: FormEvent<HTMLFormElement>) => Promise<void>;
  downloadSecurityReport: (item: SecurityAssessment) => Promise<void>;
  focusSecurityFinding: (id: string) => void;
  importSecuritySarif: (item: SecurityAssessment) => Promise<void>;
  previewSecurityReport: (item: SecurityAssessment) => Promise<void>;
  previewSecuritySarif: (event: FormEvent<HTMLFormElement>, item: SecurityAssessment) => Promise<void>;
  refreshSecurityAssessments: (preferredId?: string) => Promise<SecurityAssessment[]>;
  renewSecurityAuthorization: (event: FormEvent<HTMLFormElement>, item: SecurityAssessment) => Promise<void>;
  renewSecurityFindingRisk: (event: FormEvent<HTMLFormElement>, item: SecurityAssessment, finding: SecurityFinding) => Promise<void>;
  reopenSecurityFinding: (event: FormEvent<HTMLFormElement>, item: SecurityAssessment, finding: SecurityFinding) => Promise<void>;
  reviewSecurityClosure: (item: SecurityAssessment) => Promise<void>;
  reviewSecurityRemediation: (item: SecurityAssessment) => Promise<void>;
  runPassiveWebsiteReview: (item: SecurityAssessment, target: string) => Promise<void>;
  runSecurityDependencyReview: (item: SecurityAssessment) => Promise<void>;
  runSecurityLockReview: (item: SecurityAssessment) => Promise<void>;
  runSecuritySecretReview: (item: SecurityAssessment) => Promise<void>;
  runSecuritySourceReview: (item: SecurityAssessment) => Promise<void>;
  runSecurityWorkspaceSecretReview: (item: SecurityAssessment) => Promise<void>;
  runSecurityWorkspaceSourceReview: (item: SecurityAssessment) => Promise<void>;
  saveSecurityRemediation: (event: FormEvent<HTMLFormElement>, item: SecurityAssessment, finding: SecurityFinding) => Promise<void>;
  saveSecurityRemediationWorklist: (item: SecurityAssessment) => Promise<void>;
  SECURITY_NEXT_ACTIONS: Record<SecurityNextAction, string>;
  securityActionFilter: SecurityNextAction | "all";
  securityAssessmentId: string;
  securityAssessments: SecurityAssessment[];
  securityAuthAttested: boolean;
  securityAuthExpiry: string;
  securityAuthNote: string;
  securityBusy: boolean;
  securityClosureAcknowledged: boolean;
  securityClosureReview: SecurityClosureReview | null;
  securityComparison: { assessmentId: string; updated: number; kind: "source" | "secret"; data: SecurityReviewComparison; } | null;
  securityDependencyPath: string;
  securityDirectoryComparison: { assessmentId: string; updated: number; kind: "source" | "secret"; data: SecurityDirectoryReviewComparison; } | null;
  securityEngagement: "internal" | "authorised_test";
  securityFindingRecommendation: string;
  securityFindingSeverity: "critical" | "high" | "medium" | "low" | "informational";
  securityFindingSource: string;
  securityFindingSummary: string;
  securityFindingTarget: string;
  securityFindingTitle: string;
  securityImportTarget: string;
  securityMethods: string[];
  securityNotice: string;
  securityRenewalAcknowledged: boolean;
  securityRenewalExpiry: string;
  securityRenewalNote: string;
  securityReportPreview: { assessmentId: string; updated: number; markdown: string; } | null;
  securitySarifFileRef: RefObject<HTMLInputElement | null>;
  securitySarifPreview: { assessmentId: string; updated: number; target: string; data: SecuritySarifPreview; } | null;
  securitySecretDirectory: string;
  securitySecretPath: string;
  securitySourceDirectory: string;
  securitySourcePath: string;
  securityTargets: string;
  securityTitle: string;
  securityWorklist: { updated: number; data: SecurityRemediationWorklist; } | null;
  selectedSecurityAssessment: SecurityAssessment | undefined;
  setSecurityActionFilter: Dispatch<SetStateAction<SecurityNextAction | "all">>;
  setSecurityAssessmentId: Dispatch<SetStateAction<string>>;
  setSecurityAuthAttested: Dispatch<SetStateAction<boolean>>;
  setSecurityAuthExpiry: Dispatch<SetStateAction<string>>;
  setSecurityAuthNote: Dispatch<SetStateAction<string>>;
  setSecurityClosureAcknowledged: Dispatch<SetStateAction<boolean>>;
  setSecurityClosureReview: Dispatch<SetStateAction<SecurityClosureReview | null>>;
  setSecurityComparison: Dispatch<SetStateAction<{ assessmentId: string; updated: number; kind: "source" | "secret"; data: SecurityReviewComparison; } | null>>;
  setSecurityDependencyPath: Dispatch<SetStateAction<string>>;
  setSecurityEngagement: Dispatch<SetStateAction<"internal" | "authorised_test">>;
  setSecurityFindingRecommendation: Dispatch<SetStateAction<string>>;
  setSecurityFindingSeverity: Dispatch<SetStateAction<"critical" | "high" | "medium" | "low" | "informational">>;
  setSecurityFindingSource: Dispatch<SetStateAction<string>>;
  setSecurityFindingSummary: Dispatch<SetStateAction<string>>;
  setSecurityFindingTarget: Dispatch<SetStateAction<string>>;
  setSecurityFindingTitle: Dispatch<SetStateAction<string>>;
  setSecurityImportTarget: Dispatch<SetStateAction<string>>;
  setSecurityMethods: Dispatch<SetStateAction<string[]>>;
  setSecurityNotice: Dispatch<SetStateAction<string>>;
  setSecurityRenewalAcknowledged: Dispatch<SetStateAction<boolean>>;
  setSecurityRenewalExpiry: Dispatch<SetStateAction<string>>;
  setSecurityRenewalNote: Dispatch<SetStateAction<string>>;
  setSecurityReportPreview: Dispatch<SetStateAction<{ assessmentId: string; updated: number; markdown: string; } | null>>;
  setSecuritySarifPreview: Dispatch<SetStateAction<{ assessmentId: string; updated: number; target: string; data: SecuritySarifPreview; } | null>>;
  setSecuritySecretDirectory: Dispatch<SetStateAction<string>>;
  setSecuritySecretPath: Dispatch<SetStateAction<string>>;
  setSecuritySourceDirectory: Dispatch<SetStateAction<string>>;
  setSecuritySourcePath: Dispatch<SetStateAction<string>>;
  setSecurityTargets: Dispatch<SetStateAction<string>>;
  setSecurityTitle: Dispatch<SetStateAction<string>>;
  setSecurityWorklist: Dispatch<SetStateAction<{ updated: number; data: SecurityRemediationWorklist; } | null>>;
  status: { connected: boolean };
};

export default function SecurityView({
  stageGuardianTask,
  SECURITY_NEXT_ACTIONS,
  acceptSecurityFindingRisk,
  addSecurityFinding,
  changeSecurityAssessmentState,
  changeSecurityFindingState,
  compareSecurityDirectoryReview,
  compareSecurityReview,
  compareSecuritySarif,
  createSecurityAssessment,
  downloadSecurityReport,
  focusSecurityFinding,
  importSecuritySarif,
  previewSecurityReport,
  previewSecuritySarif,
  refreshSecurityAssessments,
  renewSecurityAuthorization,
  renewSecurityFindingRisk,
  reopenSecurityFinding,
  reviewSecurityClosure,
  reviewSecurityRemediation,
  runPassiveWebsiteReview,
  runSecurityDependencyReview,
  runSecurityLockReview,
  runSecuritySecretReview,
  runSecuritySourceReview,
  runSecurityWorkspaceSecretReview,
  runSecurityWorkspaceSourceReview,
  saveSecurityRemediation,
  saveSecurityRemediationWorklist,
  securityActionFilter,
  securityAssessmentId,
  securityAssessments,
  securityAuthAttested,
  securityAuthExpiry,
  securityAuthNote,
  securityBusy,
  securityClosureAcknowledged,
  securityClosureReview,
  securityComparison,
  securityDependencyPath,
  securityDirectoryComparison,
  securityEngagement,
  securityFindingRecommendation,
  securityFindingSeverity,
  securityFindingSource,
  securityFindingSummary,
  securityFindingTarget,
  securityFindingTitle,
  securityImportTarget,
  securityMethods,
  securityNotice,
  securityRenewalAcknowledged,
  securityRenewalExpiry,
  securityRenewalNote,
  securityReportPreview,
  securitySarifFileRef,
  securitySarifPreview,
  securitySecretDirectory,
  securitySecretPath,
  securitySourceDirectory,
  securitySourcePath,
  securityTargets,
  securityTitle,
  securityWorklist,
  selectedSecurityAssessment,
  setSecurityActionFilter,
  setSecurityAssessmentId,
  setSecurityAuthAttested,
  setSecurityAuthExpiry,
  setSecurityAuthNote,
  setSecurityClosureAcknowledged,
  setSecurityClosureReview,
  setSecurityComparison,
  setSecurityDependencyPath,
  setSecurityEngagement,
  setSecurityFindingRecommendation,
  setSecurityFindingSeverity,
  setSecurityFindingSource,
  setSecurityFindingSummary,
  setSecurityFindingTarget,
  setSecurityFindingTitle,
  setSecurityImportTarget,
  setSecurityMethods,
  setSecurityNotice,
  setSecurityRenewalAcknowledged,
  setSecurityRenewalExpiry,
  setSecurityRenewalNote,
  setSecurityReportPreview,
  setSecuritySarifPreview,
  setSecuritySecretDirectory,
  setSecuritySecretPath,
  setSecuritySourceDirectory,
  setSecuritySourcePath,
  setSecurityTargets,
  setSecurityTitle,
  setSecurityWorklist,
  status
}: SecurityViewProps) {
  const duplicateFindings = matchingManualFindings(selectedSecurityAssessment?.findings ?? [], {
    title: securityFindingTitle, severity: securityFindingSeverity, target: securityFindingTarget,
    source: securityFindingSource, summary: securityFindingSummary, recommendation: securityFindingRecommendation,
  });
  return (
          <section className="panel panel-council" aria-label="Defensive security assessment workspace">
            <p className="eyebrow">Guardian · local assessment records</p>
            <h2>Security assessments</h2>
            <p className="offline-notice" role="note">The desktop can review one explicitly named Python file, a bounded Python subtree or one dependency manifest inside the current runtime workspace. An authorised local secret-candidate review records only redacted metadata. These local checks are read-only: source is never executed, and no network or provider is contacted. They are not full SAST, secret scanning or vulnerability advisory checks. External scanners, DAST, penetration tests and target-code execution remain disabled pending verified OS-enforced isolation.</p>
            {!status.connected && <p role="alert">Connect the local runtime to use the assessment workspace.</p>}
            {securityNotice && <p role="status" aria-label="Security assessment status">{securityNotice}</p>}
            <details className="guardian-section" open>
              <summary>New assessment scope</summary>
            <form className="council-form" onSubmit={(event) => void createSecurityAssessment(event)} aria-label="Create security assessment">
              <h3>New assessment record</h3>
              <label>Assessment name<input aria-label="Security assessment name" maxLength={120} value={securityTitle} onChange={(event) => setSecurityTitle(event.target.value)} /></label>
              <label>Assessment type<select aria-label="Assessment type" value={securityEngagement} onChange={(event) => setSecurityEngagement(event.target.value as typeof securityEngagement)}><option value="internal">Internal defensive review</option><option value="authorised_test">Authorised test</option></select></label>
              <label>Exact target allowlist · one host or origin per line<textarea aria-label="Assessment target allowlist" maxLength={6000} rows={3} value={securityTargets} onChange={(event) => setSecurityTargets(event.target.value)} placeholder="https://example.org&#10;127.0.0.1:8080&#10;workspace://current for local source review" /></label>
              <small>Wildcards, CIDR ranges, credentials, URL paths and query strings are rejected. Remote HTTP is rejected. `workspace://current` is allowed only for internal local Python source, requirements.txt, PEP 621 pyproject.toml or package.json dependency review, secret-candidate review and report import. Listing a target does not contact it.</small>
              <fieldset><legend>Permitted review methods</legend>{[
                ["source_review", "Source review"], ["dependency_review", "Dependency review"], ["secret_review", "Secret review"],
                ["website_passive", "Passive website review"], ["api_passive", "Passive API review"], ["network_discovery", "Network discovery"],
                ["container_review", "Container review"], ["infrastructure_review", "Infrastructure review"], ["ai_agent_review", "AI agent review"],
                ["prompt_injection_review", "Prompt-injection review"], ["permission_review", "Permissions and isolation"], ["configuration_review", "Configuration review"],
                ["report_import", "Import external SARIF report (no scanning)"],
              ].map(([value, label]) => <label key={value}><input type="checkbox" checked={securityMethods.includes(value)} onChange={(event) => setSecurityMethods((items) => event.target.checked ? [...items, value] : items.filter((item) => item !== value))} /> {label}</label>)}</fieldset>
              <label><input type="checkbox" checked={securityAuthAttested} onChange={(event) => setSecurityAuthAttested(event.target.checked)} /> I confirm I own these targets or have permission to assess them</label>
              {securityAuthAttested && <>
                <label>Authorisation reference<input aria-label="Authorisation reference" maxLength={300} value={securityAuthNote} onChange={(event) => setSecurityAuthNote(event.target.value)} placeholder="Engagement or internal approval reference" /></label>
                <label>Authorisation expires<input aria-label="Authorisation expiry" type="datetime-local" value={securityAuthExpiry} onChange={(event) => setSecurityAuthExpiry(event.target.value)} /></label>
                <p className="muted">This is your local attestation, not independent proof of authorisation. It grants no scanner, network or filesystem capability.</p>
              </>}
              <button type="submit" disabled={!status.connected || securityBusy || !securityTitle.trim() || !securityTargets.trim() || securityMethods.length === 0}>Create local assessment record</button>
            </form>
            </details>
            <details className="guardian-section" open>
              <summary>Assessment history and findings</summary>
            <section className="candidate" aria-label="Saved security assessments">
              <h3>Assessment history</h3>
              <GuardianBrainReportRecovery disabled={!status.connected || securityBusy} />
              <GuardianRiskQueue assessments={securityAssessments} selectedId={securityAssessmentId}
                disabled={!status.connected || securityBusy} onRefresh={() => refreshSecurityAssessments()}
                onFocus={focusSecurityFinding} onSelect={(id) => {
                  setSecurityAssessmentId(id); setSecurityReportPreview(null); setSecurityWorklist(null);
                  setSecurityComparison(null); setSecuritySarifPreview(null); setSecurityClosureReview(null);
                  setSecurityClosureAcknowledged(false); setSecurityRenewalNote("");
                  setSecurityRenewalExpiry(""); setSecurityRenewalAcknowledged(false);
                }} />
              <GuardianRemediationQueue assessments={securityAssessments} selectedId={securityAssessmentId}
                disabled={!status.connected || securityBusy} onFocus={focusSecurityFinding} onSelect={(id) => {
                  setSecurityAssessmentId(id); setSecurityReportPreview(null); setSecurityWorklist(null);
                  setSecurityComparison(null); setSecuritySarifPreview(null); setSecurityClosureReview(null);
                  setSecurityClosureAcknowledged(false); setSecurityRenewalNote("");
                  setSecurityRenewalExpiry(""); setSecurityRenewalAcknowledged(false);
                }} />
              <button type="button" disabled={!status.connected || securityBusy} onClick={() => void refreshSecurityAssessments().catch((error) => setSecurityNotice(String(error)))}>Refresh assessment records</button>
              {securityAssessments.length === 0 ? <p className="muted">No local security assessments have been recorded.</p> : <label>Selected assessment<select aria-label="Selected security assessment" value={securityAssessmentId} onChange={(event) => { setSecurityAssessmentId(event.target.value); setSecurityReportPreview(null); setSecurityWorklist(null); setSecurityComparison(null); setSecuritySarifPreview(null); setSecurityClosureReview(null); setSecurityClosureAcknowledged(false); setSecurityRenewalNote(""); setSecurityRenewalExpiry(""); setSecurityRenewalAcknowledged(false); }}>{securityAssessments.map((item) => <option key={item.id} value={item.id}>{item.title} · {item.state} · {item.findings.length} findings</option>)}</select></label>}
              {selectedSecurityAssessment && <>
                <article className="candidate" aria-label={`Assessment ${selectedSecurityAssessment.title}`}>
                  <strong>{selectedSecurityAssessment.title}</strong>
                  <span>{selectedSecurityAssessment.engagement.replace("_", " ")} · {selectedSecurityAssessment.state} · created {new Date(selectedSecurityAssessment.created * 1000).toLocaleString()}</span>
                  <p>Exact allowlist: {selectedSecurityAssessment.targets.join(", ")}</p>
                  <p>Permitted methods: {selectedSecurityAssessment.methods.join(", ")}</p>
                  <p className="muted">No assessment is running in the background. Any local authorisation attestation is not independently verified.</p>
                  <GuardianDraftScopeCopy key={`${selectedSecurityAssessment.id}:${selectedSecurityAssessment.updated}`} source={selectedSecurityAssessment}
                    disabled={!status.connected || securityBusy} onCreated={(id) => refreshSecurityAssessments(id)} />
                  {selectedSecurityAssessment.state !== "closed" && <form className="council-form" aria-label={selectedSecurityAssessment.state === "draft" ? "Authorise draft assessment" : "Renew assessment authorisation"} onSubmit={(event) => void renewSecurityAuthorization(event, selectedSecurityAssessment)}>
                    <h4>{selectedSecurityAssessment.state === "draft" ? "Authorise this saved draft scope" : "Renew authorisation for this exact scope"}</h4>
                    <p>Current expiry: {selectedSecurityAssessment.authorization_expires ? new Date(selectedSecurityAssessment.authorization_expires * 1000).toLocaleString() : "not recorded"}. The saved targets and methods will stay the same; an approved draft becomes authorised but does not start an assessment.</p>
                    <label>New authorisation reference<input aria-label="Renewal authorisation reference" maxLength={300} required value={securityRenewalNote} onChange={(event) => setSecurityRenewalNote(event.target.value)} /></label>
                    <label>New authorisation expiry<input aria-label="Renewal authorisation expiry" type="datetime-local" required value={securityRenewalExpiry} onChange={(event) => setSecurityRenewalExpiry(event.target.value)} /></label>
                    <label><input type="checkbox" checked={securityRenewalAcknowledged} onChange={(event) => setSecurityRenewalAcknowledged(event.target.checked)} /> I confirm I still own or have permission to assess every saved target using the saved methods</label>
                    <small>A renewal must extend the previous expiry; every expiry must be within one year. Your reference is checked but not retained. This action does not run a scanner, contact a target or resume a paused assessment.</small>
                    <button type="submit" disabled={!status.connected || securityBusy || !securityRenewalAcknowledged || !securityRenewalNote.trim() || !securityRenewalExpiry}>{selectedSecurityAssessment.state === "draft" ? "Authorise unchanged draft" : "Renew this exact assessment scope"}</button>
                  </form>}
                  {selectedSecurityAssessment.methods.includes("report_import") && selectedSecurityAssessment.state !== "closed" &&
                    <GuardianBanditImport key={`${selectedSecurityAssessment.id}:${selectedSecurityAssessment.updated}`} assessment={selectedSecurityAssessment}
                      connected={status.connected && !securityBusy} onImported={async () => { await refreshSecurityAssessments(selectedSecurityAssessment.id); }} />}
                  {selectedSecurityAssessment.engagement === "internal" && selectedSecurityAssessment.targets.length === 1 && selectedSecurityAssessment.targets[0] === "workspace://current" && selectedSecurityAssessment.methods.includes("source_review") && selectedSecurityAssessment.state !== "closed" && <>
                    <form className="council-form" aria-label="Review one local Python source file" onSubmit={(event) => { event.preventDefault(); void runSecuritySourceReview(selectedSecurityAssessment); }}><h4>Single-file Python source review</h4><label>Workspace-relative Python path<input aria-label="Python source review path" maxLength={400} value={securitySourcePath} onChange={(event) => setSecuritySourcePath(event.target.value)} placeholder="src/omnix/module.py" /></label><small>One UTF-8 `.py` file, maximum 2 MB. Reads are handle-pinned beneath the existing workspace root. Source text and matched values are not saved.</small><button type="submit" disabled={!status.connected || securityBusy || !securitySourcePath.trim() || !["authorised", "active"].includes(selectedSecurityAssessment.state)}>Run read-only source review</button></form>
                    <form className="council-form" aria-label="Review a local Python source directory" onSubmit={(event) => { event.preventDefault(); void runSecurityWorkspaceSourceReview(selectedSecurityAssessment); }}><h4>Workspace Python review</h4><label>Workspace-relative directory<input aria-label="Python source review directory" maxLength={360} value={securitySourceDirectory} onChange={(event) => setSecuritySourceDirectory(event.target.value)} placeholder="src/omnix" /></label><small>Up to 100 UTF-8 Python files, 512 KB per file and 4 MB total. Traversal is capped at 2,000 directories and 20,000 entries; common generated, dependency and build directories are excluded. Symlinks and Windows reparse points are skipped; every file is reopened through the pinned workspace reader. At most 50 candidate findings are stored; a truncated walk is reported as partial. File text is never persisted.</small><button type="submit" disabled={!status.connected || securityBusy || !securitySourceDirectory.trim() || !["authorised", "active"].includes(selectedSecurityAssessment.state)}>Review workspace Python source</button></form>
                  </>}
                  {selectedSecurityAssessment.engagement === "internal" && selectedSecurityAssessment.targets.length === 1 && selectedSecurityAssessment.targets[0] === "workspace://current" && selectedSecurityAssessment.methods.includes("dependency_review") && selectedSecurityAssessment.state !== "closed" && <form className="council-form" aria-label="Review local dependency manifest" onSubmit={(event) => { event.preventDefault(); void runSecurityDependencyReview(selectedSecurityAssessment); }}>
                    <h4>Local dependency manifest review</h4>
                    <label>Workspace-relative requirements.txt, pyproject.toml or package.json path<input aria-label="Dependency manifest review path" maxLength={400} value={securityDependencyPath} onChange={(event) => setSecurityDependencyPath(event.target.value)} placeholder="desktop/package.json" /></label>
                    <small>Reads one UTF-8 file of at most 512 KB. requirements.txt checks pins, direct references, index options and included files without following them. pyproject.toml checks PEP 621 project and build requirements; Poetry-specific and generated dependencies are not inspected. package.json checks direct, development and optional dependencies. Its separate lockfile action reads a neighbouring package-lock.json v2/v3 up to 2 MB and checks root declarations plus direct package metadata. No npm command, lockfile integrity verification, package resolution or advisory lookup runs. Package names, URLs and file text are discarded. These are limited configuration heuristics, not a vulnerability scan or CVE check.</small>
                    <button type="submit" disabled={!status.connected || securityBusy || !securityDependencyPath.trim() || !["authorised", "active"].includes(selectedSecurityAssessment.state) || !selectedSecurityAssessment.authorization_expires || selectedSecurityAssessment.authorization_expires <= Date.now() / 1000}>Review local dependency manifest</button>
                    <GuardianDependencyComparison key={`${selectedSecurityAssessment.id}:${selectedSecurityAssessment.updated}:${securityDependencyPath}`} assessment={selectedSecurityAssessment} path={securityDependencyPath} disabled={!status.connected || securityBusy} />
                    {securityDependencyPath.trim().replaceAll("\\", "/").split("/").at(-1)?.toLowerCase() === "package.json" && <><button type="button" onClick={() => void runSecurityLockReview(selectedSecurityAssessment)} disabled={!status.connected || securityBusy || !["authorised", "active"].includes(selectedSecurityAssessment.state) || !selectedSecurityAssessment.authorization_expires || selectedSecurityAssessment.authorization_expires <= Date.now() / 1000}>Corroborate neighbouring package-lock</button></>}
                  </form>}
                  {selectedSecurityAssessment.engagement === "internal" && selectedSecurityAssessment.targets.length === 1 && selectedSecurityAssessment.targets[0] === "workspace://current" && selectedSecurityAssessment.methods.includes("secret_review") && selectedSecurityAssessment.state !== "closed" && <form className="council-form" aria-label="Review one local Python file for secret candidates" onSubmit={(event) => { event.preventDefault(); void runSecuritySecretReview(selectedSecurityAssessment); }}><h4>Local secret-candidate review</h4><label>Workspace-relative Python path<input aria-label="Secret candidate review path" maxLength={400} value={securitySecretPath} onChange={(event) => setSecuritySecretPath(event.target.value)} placeholder="src/omnix/module.py" /></label><small>Read-only, bounded and limited to one Python file. The assessment must explicitly authorise this method. Candidate values, source snippets and file content are never returned to the desktop or stored in findings. Results are heuristic and require manual verification.</small><button type="submit" disabled={!status.connected || securityBusy || !securitySecretPath.trim() || !["authorised", "active"].includes(selectedSecurityAssessment.state)}>Review local secret candidates</button></form>}
                  {selectedSecurityAssessment.engagement === "internal" && selectedSecurityAssessment.targets.length === 1 && selectedSecurityAssessment.targets[0] === "workspace://current" && selectedSecurityAssessment.methods.includes("secret_review") && selectedSecurityAssessment.state !== "closed" && <form className="council-form" aria-label="Review local Python workspace for secret candidates" onSubmit={(event) => { event.preventDefault(); void runSecurityWorkspaceSecretReview(selectedSecurityAssessment); }}><h4>Bounded workspace secret-candidate review</h4><label>Workspace-relative directory<input aria-label="Secret candidate review directory" maxLength={360} value={securitySecretDirectory} onChange={(event) => setSecuritySecretDirectory(event.target.value)} placeholder="src/omnix" /></label><small>Only bounded Python source under this directory is read. Symlinks and generated folders are skipped; candidate values and source text are never stored. A truncated walk is reported as partial. This does not establish whether any credential is valid or exposed.</small><button type="submit" disabled={!status.connected || securityBusy || !securitySecretDirectory.trim() || !["authorised", "active"].includes(selectedSecurityAssessment.state)}>Review workspace secret candidates</button></form>}
                  {selectedSecurityAssessment.methods.includes("website_passive") && ["authorised", "active"].includes(selectedSecurityAssessment.state) && selectedSecurityAssessment.authorization_expires != null && selectedSecurityAssessment.authorization_expires > Date.now() / 1000 && selectedSecurityAssessment.targets.filter((target) => target.startsWith("https://")).map((target) => <button key={target} type="button" disabled={!status.connected || securityBusy} onClick={() => void runPassiveWebsiteReview(selectedSecurityAssessment, target)}>Review HTTPS headers · {target}</button>)}
                  {selectedSecurityAssessment.methods.includes("report_import") && selectedSecurityAssessment.state !== "closed" && <form className="council-form" aria-label="Import an external SARIF report" onSubmit={(event) => void previewSecuritySarif(event, selectedSecurityAssessment)}>
                    <h4>Import external SARIF 2.1.0</h4>
                    <label>Exact target covered by this report<select aria-label="SARIF assessment target" value={securityImportTarget} disabled={securityBusy} onChange={(event) => { setSecurityImportTarget(event.target.value); setSecuritySarifPreview(null); }}><option value="">Choose allowlisted target</option>{selectedSecurityAssessment.targets.map((target) => <option key={target} value={target}>{target}</option>)}</select></label>
                    <label>Scanner report<input ref={securitySarifFileRef} aria-label="SARIF report file" name="sarifFile" type="file" accept=".sarif,.json,application/json" disabled={!status.connected || securityBusy || !["authorised", "active"].includes(selectedSecurityAssessment.state)} onChange={() => setSecuritySarifPreview(null)} /></label>
                    <small>Maximum 600 KB; up to 500 results and 200 imported findings. Review the exact target, digest and counts before saving. This parses a limited SARIF subset without validating scanner claims. Raw messages, snippets, credentials and report content are discarded; no scanner runs and no target is contacted.</small>
                    <button type="submit" disabled={!status.connected || securityBusy || !securityImportTarget || !["authorised", "active"].includes(selectedSecurityAssessment.state) || !selectedSecurityAssessment.authorization_expires || selectedSecurityAssessment.authorization_expires <= Date.now() / 1000}>Preview report metadata without saving</button>
                    <button type="button" disabled={!status.connected || securityBusy || !securityImportTarget || !["authorised", "active"].includes(selectedSecurityAssessment.state) || !selectedSecurityAssessment.authorization_expires || selectedSecurityAssessment.authorization_expires <= Date.now() / 1000} onClick={() => void compareSecuritySarif(selectedSecurityAssessment)}>Compare selected report with last saved import</button>
                    {securitySarifPreview?.assessmentId === selectedSecurityAssessment.id && securitySarifPreview.updated === selectedSecurityAssessment.updated && securitySarifPreview.target === securityImportTarget && <section className="candidate" aria-label="SARIF import review">
                      <h5>Review unverified report metadata</h5>
                      <p>Target: {securitySarifPreview.target} · {securitySarifPreview.data.results_seen} result(s) · {securitySarifPreview.data.findings_imported} finding(s).</p>
                      <p>Report SHA-256: <code>{securitySarifPreview.data.sha256}</code></p>
                      <GuardianLocalReportReview format="sarif" digest={securitySarifPreview.data.sha256}
                        count={securitySarifPreview.data.findings_imported} getFile={() => securitySarifFileRef.current?.files?.[0]}
                        disabled={!status.connected || securityBusy} />
                      <small>These are unverified external claims. The selected file is checked again against this digest before import; preview saved no findings.</small>
                      {securitySarifPreview.data.import_status === "already_imported" && <p role="status">This exact report was already imported into this assessment. Import is unavailable.</p>}
                      <button type="button" disabled={!status.connected || securityBusy || securitySarifPreview.data.import_status !== "available" || !["authorised", "active"].includes(selectedSecurityAssessment.state) || !selectedSecurityAssessment.authorization_expires || selectedSecurityAssessment.authorization_expires <= Date.now() / 1000} onClick={() => void importSecuritySarif(selectedSecurityAssessment)}>Import this reviewed report</button>
                    </section>}
                  </form>}
                  {selectedSecurityAssessment.engagement === "internal" && selectedSecurityAssessment.targets.length === 1 && selectedSecurityAssessment.targets[0] === "workspace://current" && selectedSecurityAssessment.methods.includes("source_review") && <button type="button" disabled={!status.connected || securityBusy || !securitySourcePath.trim() || !["authorised", "active"].includes(selectedSecurityAssessment.state) || !selectedSecurityAssessment.authorization_expires || selectedSecurityAssessment.authorization_expires <= Date.now() / 1000} onClick={() => void compareSecurityReview(selectedSecurityAssessment, "source")}>Compare file with last saved source review</button>}
                  {selectedSecurityAssessment.engagement === "internal" && selectedSecurityAssessment.targets.length === 1 && selectedSecurityAssessment.targets[0] === "workspace://current" && selectedSecurityAssessment.methods.includes("secret_review") && <button type="button" disabled={!status.connected || securityBusy || !securitySecretPath.trim() || !["authorised", "active"].includes(selectedSecurityAssessment.state) || !selectedSecurityAssessment.authorization_expires || selectedSecurityAssessment.authorization_expires <= Date.now() / 1000} onClick={() => void compareSecurityReview(selectedSecurityAssessment, "secret")}>Compare file with last saved secret review</button>}
                  {selectedSecurityAssessment.engagement === "internal" && selectedSecurityAssessment.targets.length === 1 && selectedSecurityAssessment.targets[0] === "workspace://current" && selectedSecurityAssessment.methods.includes("source_review") && <button type="button" disabled={!status.connected || securityBusy || !securitySourceDirectory.trim() || !["authorised", "active"].includes(selectedSecurityAssessment.state) || !selectedSecurityAssessment.authorization_expires || selectedSecurityAssessment.authorization_expires <= Date.now() / 1000} onClick={() => void compareSecurityDirectoryReview(selectedSecurityAssessment, "source")}>Compare directory with last saved source review</button>}
                  {selectedSecurityAssessment.engagement === "internal" && selectedSecurityAssessment.targets.length === 1 && selectedSecurityAssessment.targets[0] === "workspace://current" && selectedSecurityAssessment.methods.includes("secret_review") && <button type="button" disabled={!status.connected || securityBusy || !securitySecretDirectory.trim() || !["authorised", "active"].includes(selectedSecurityAssessment.state) || !selectedSecurityAssessment.authorization_expires || selectedSecurityAssessment.authorization_expires <= Date.now() / 1000} onClick={() => void compareSecurityDirectoryReview(selectedSecurityAssessment, "secret")}>Compare directory with last saved secret review</button>}
                  {securityComparison?.assessmentId === selectedSecurityAssessment.id && securityComparison.updated === selectedSecurityAssessment.updated && securityComparison.data.path === (securityComparison.kind === "source" ? securitySourcePath : securitySecretPath).trim().replaceAll("\\", "/") && <section className="candidate" aria-label="Guardian file review comparison">
                    <h4>Last saved review compared with current file</h4>
                    <p>{securityComparison.kind === "secret" ? "Secret-candidate" : "Python pattern"} review · {securityComparison.data.path} · {securityComparison.data.status === "unchanged" ? "same source and candidate count" : "changed; owner review required"}</p>
                    <p>Saved: {securityComparison.data.baseline_candidate_count} candidate(s) · SHA-256 <code>{securityComparison.data.baseline_sha256}</code></p>
                    <p>Current: {securityComparison.data.current_candidate_count} candidate(s) · SHA-256 <code>{securityComparison.data.current_sha256}</code></p>
                    <ReviewRuleChanges rows={securityComparison.data.rule_deltas} />
                    <small>This is a read-only comparison at the time you clicked. It does not change findings, verify a fix or save a new review. Candidate counts are heuristic.</small>
                  </section>}
                  {securityDirectoryComparison?.assessmentId === selectedSecurityAssessment.id && securityDirectoryComparison.updated === selectedSecurityAssessment.updated && securityDirectoryComparison.data.path === `${(securityDirectoryComparison.kind === "source" ? securitySourceDirectory : securitySecretDirectory).trim().replaceAll("\\", "/")}/**/*.py` && <section className="candidate" aria-label="Guardian directory review comparison">
                    <h4>Last saved directory review compared with current files</h4>
                    <p>{securityDirectoryComparison.kind === "secret" ? "Secret-candidate" : "Python pattern"} review · {securityDirectoryComparison.data.path} · {securityDirectoryComparison.data.status === "unchanged" ? "same bounded scan" : securityDirectoryComparison.data.status === "partial_requires_owner_review" ? "partial coverage; owner review required" : "changed; owner review required"}</p>
                    <p>Saved: {securityDirectoryComparison.data.baseline_files_scanned} scanned, {securityDirectoryComparison.data.baseline_skipped_files} skipped, {securityDirectoryComparison.data.baseline_candidate_count} candidate(s) · SHA-256 <code>{securityDirectoryComparison.data.baseline_sha256}</code></p>
                    <p>Current: {securityDirectoryComparison.data.current_files_scanned} scanned, {securityDirectoryComparison.data.current_skipped_files} skipped, {securityDirectoryComparison.data.current_candidate_count} candidate(s) · SHA-256 <code>{securityDirectoryComparison.data.current_sha256}</code></p>
                    <ReviewRuleChanges rows={securityDirectoryComparison.data.rule_deltas} />
                    {(securityDirectoryComparison.data.baseline_traversal_truncated || securityDirectoryComparison.data.current_traversal_truncated) && <p>At least one directory walk reached its safety limit.</p>}
                    <small>Only files within the bounded scan are compared. Skipped files or truncated traversal mean coverage is partial, even when the digest matches. This check does not change findings or verify a fix.</small>
                  </section>}
                  <GuardianAssessmentTimeline key={`timeline-${selectedSecurityAssessment.id}:${selectedSecurityAssessment.updated}`} assessmentId={selectedSecurityAssessment.id} updated={selectedSecurityAssessment.updated} disabled={!status.connected || securityBusy} />
                  <GuardianReportHistory key={`report-history-${selectedSecurityAssessment.id}:${selectedSecurityAssessment.updated}`} assessment={selectedSecurityAssessment} disabled={!status.connected || securityBusy} />
                  <GuardianScopeCoverageReview key={`${selectedSecurityAssessment.id}:${selectedSecurityAssessment.updated}`} assessment={selectedSecurityAssessment} disabled={!status.connected || securityBusy} onStage={stageGuardianTask} />
                  <GuardianCarryForward key={`carry-${selectedSecurityAssessment.id}`} destination={selectedSecurityAssessment} assessments={securityAssessments} disabled={!status.connected || securityBusy} onRecorded={() => refreshSecurityAssessments(selectedSecurityAssessment.id)} />
                  <GuardianFindingComparison key={`finding-comparison-${selectedSecurityAssessment.id}:${selectedSecurityAssessment.updated}`} assessment={selectedSecurityAssessment} assessments={securityAssessments} disabled={!status.connected || securityBusy} onFocus={focusSecurityFinding} />
                  <GuardianCoverageComparison key={`${selectedSecurityAssessment.id}:${selectedSecurityAssessment.updated}`} assessment={selectedSecurityAssessment} assessments={securityAssessments} disabled={!status.connected || securityBusy} />
                  <SavedAssessmentSarifExport key={`${selectedSecurityAssessment.id}:${selectedSecurityAssessment.updated}`} assessmentId={selectedSecurityAssessment.id} disabled={!status.connected || securityBusy} />
                  <GuardianSelectedReport key={`selected-report-${selectedSecurityAssessment.id}:${selectedSecurityAssessment.updated}`} assessment={selectedSecurityAssessment} disabled={!status.connected || securityBusy} />
                  <button type="button" disabled={!status.connected || securityBusy} onClick={() => void previewSecurityReport(selectedSecurityAssessment)}>Preview redacted Markdown report</button>
                  <button type="button" disabled={!status.connected || securityBusy} onClick={() => void reviewSecurityRemediation(selectedSecurityAssessment)}>Review remediation worklist</button>
                  {securityWorklist?.data.assessment_id === selectedSecurityAssessment.id && securityWorklist.updated === selectedSecurityAssessment.updated && <section className="candidate" aria-label="Remediation worklist">
                    <h4>Remediation worklist</h4>
                    <button type="button" disabled={!status.connected || securityBusy} onClick={() => void saveSecurityRemediationWorklist(selectedSecurityAssessment)}>Save reviewed metadata worklist CSV</button>
                    <p>{securityWorklist.data.unresolved_count} unresolved · {securityWorklist.data.overdue_count} overdue · {securityWorklist.data.critical_or_high_count} critical or high</p>
                    <p className="muted">As of {securityWorklist.data.as_of_utc} UTC. Derived from saved assessor records; findings and remediation are not independently verified.</p>
                    {selectedSecurityAssessment.state !== "closed" && securityWorklist.data.items.length > 0 && <GuardianWorklistTaskDraft
                      key={`${selectedSecurityAssessment.id}:${selectedSecurityAssessment.updated}:${securityWorklist.data.as_of_utc}`}
                      assessment={selectedSecurityAssessment} worklist={securityWorklist.data} disabled={!status.connected || securityBusy} onStage={stageGuardianTask} />}
                    <label>Filter by next review action<select aria-label="Filter remediation worklist by next action" value={securityActionFilter} onChange={(event) => setSecurityActionFilter(event.target.value as SecurityNextAction | "all")}><option value="all">All actions</option>{(Object.keys(SECURITY_NEXT_ACTIONS) as SecurityNextAction[]).map((action) => <option key={action} value={action}>{SECURITY_NEXT_ACTIONS[action]}</option>)}</select></label>
                    <p className="muted">Suggested actions use the saved state and current plan or verification record. Open a finding to review it and make any change explicitly. The CSV includes the full worklist regardless of this filter.</p>
                    {securityWorklist.data.items.length === 0 ? <p>No unresolved findings.</p> : <ol>{securityWorklist.data.items.filter((entry) => securityActionFilter === "all" || entry.next_action === securityActionFilter).map((entry) => <li key={entry.finding_id}>{entry.severity} · {entry.state} · {entry.timing.replace("_", " ")}{entry.due_date ? ` · ${entry.due_date}` : ""} · {SECURITY_NEXT_ACTIONS[entry.next_action]} <button type="button" onClick={() => focusSecurityFinding(entry.finding_id)}>View finding</button></li>)}</ol>}
                    <h5>Accepted risks needing review</h5>
                    <p>{securityWorklist.data.accepted_reviews_due_count} due or missing a date · {securityWorklist.data.accepted_review_count} accepted risks</p>
                    {securityWorklist.data.accepted_reviews.length === 0 ? <p>No accepted risks.</p> : <ol>{securityWorklist.data.accepted_reviews.filter((entry) => securityActionFilter === "all" || entry.next_action === securityActionFilter).map((entry) => <li key={entry.finding_id}>{entry.severity} · {entry.timing.replace("_", " ")}{entry.review_due_date ? ` · review by ${entry.review_due_date}` : " · review date missing"} · {SECURITY_NEXT_ACTIONS[entry.next_action]} <button type="button" onClick={() => focusSecurityFinding(entry.finding_id)}>View finding</button></li>)}</ol>}
                    {securityActionFilter !== "all" && ![...securityWorklist.data.items, ...securityWorklist.data.accepted_reviews].some((entry) => entry.next_action === securityActionFilter) && <p role="status">No findings match this action.</p>}
                  </section>}
                  {securityReportPreview?.assessmentId === selectedSecurityAssessment.id && securityReportPreview.updated === selectedSecurityAssessment.updated && <section className="candidate" aria-label="Security report preview">
                    <h4>Report preview</h4>
                    <p className="muted">Review targets, finding summaries and owner notes before saving. This plain-text preview stays in this window; no report file is created until you choose Save.</p>
                    <textarea aria-label="Redacted security report preview" value={securityReportPreview.markdown} readOnly rows={16} />
                    <button type="button" disabled={!status.connected || securityBusy} onClick={() => void downloadSecurityReport(selectedSecurityAssessment)}>Save reviewed Markdown report</button>
                  </section>}
                  {(selectedSecurityAssessment.state === "authorised" || selectedSecurityAssessment.state === "paused") && <button type="button" disabled={securityBusy} onClick={() => void changeSecurityAssessmentState(selectedSecurityAssessment, selectedSecurityAssessment.state === "paused" ? "active" : "active")}>Begin local evidence tracking</button>}
                  {selectedSecurityAssessment.state === "active" && <button type="button" disabled={securityBusy} onClick={() => void changeSecurityAssessmentState(selectedSecurityAssessment, "paused")}>Emergency stop</button>}
                  {selectedSecurityAssessment.state !== "closed" && <button type="button" disabled={!status.connected || securityBusy} onClick={() => void reviewSecurityClosure(selectedSecurityAssessment)}>Review assessment closure</button>}
                  {securityClosureReview?.assessment_id === selectedSecurityAssessment.id && securityClosureReview.updated === selectedSecurityAssessment.updated && securityClosureReview.state === selectedSecurityAssessment.state && <section className="candidate" aria-label="Assessment closure review">
                    <h4>Closure review</h4>
                    <p>{securityClosureReview.total_findings} saved finding(s) · {securityClosureReview.unresolved_count} unresolved · {securityClosureReview.critical_or_high_unresolved_count} critical or high unresolved · {securityClosureReview.accepted_reviews_due_count} accepted-risk review(s) due · {securityClosureReview.fixed_count} owner-marked fixed.</p>
                    <p className="muted">As of {securityClosureReview.as_of_utc} UTC. These are saved assessor states, not independently verified outcomes. Unresolved findings and due risk reviews remain visible in the closed report.</p>
                    <GuardianClosureExceptions assessment={selectedSecurityAssessment} review={securityClosureReview} disabled={!status.connected || securityBusy} onFocus={focusSecurityFinding} onStage={stageGuardianTask} />
                    <label><input type="checkbox" checked={securityClosureAcknowledged} disabled={securityBusy} onChange={(event) => setSecurityClosureAcknowledged(event.target.checked)} /> I reviewed these counts and acknowledge that closing this record does not resolve outstanding findings or accepted-risk reviews.</label>
                    <button type="button" disabled={!status.connected || securityBusy || !securityClosureAcknowledged} onClick={() => void changeSecurityAssessmentState(selectedSecurityAssessment, "closed")}>Close this reviewed record</button>
                  </section>}
                </article>
                {selectedSecurityAssessment.state !== "draft" && selectedSecurityAssessment.state !== "closed" && <form className="council-form" onSubmit={(event) => void addSecurityFinding(event)} aria-label="Record a security finding">
                  <h3>Record reviewed finding</h3>
                  {(!selectedSecurityAssessment.authorization_expires || selectedSecurityAssessment.authorization_expires <= Date.now() / 1000) && <p role="note">This assessment's authorisation has expired. Renew the exact saved scope above before recording a new finding. Existing findings remain available for review.</p>}
                  <label>Finding title<input aria-label="Security finding title" maxLength={160} value={securityFindingTitle} onChange={(event) => setSecurityFindingTitle(event.target.value)} /></label>
                  <label>Severity<select aria-label="Security finding severity" value={securityFindingSeverity} onChange={(event) => setSecurityFindingSeverity(event.target.value as SecurityFinding["severity"])}>{["critical", "high", "medium", "low", "informational"].map((value) => <option key={value} value={value}>{value}</option>)}</select></label>
                  <label>In-scope target<select aria-label="Finding target" value={securityFindingTarget} onChange={(event) => setSecurityFindingTarget(event.target.value)}><option value="">Choose exact target</option>{selectedSecurityAssessment.targets.map((target) => <option key={target} value={target}>{target}</option>)}</select></label>
                  <label>Assessor evidence source<input aria-label="Finding source" maxLength={80} value={securityFindingSource} onChange={(event) => setSecurityFindingSource(event.target.value)} placeholder="Manual review or named report" /></label>
                  <small>Describe your own review or named report. OMNI-X review and imported SARIF labels are reserved for those guarded intake paths; this free-text field does not verify provenance.</small>
                  <label>Redacted summary<textarea aria-label="Finding summary" maxLength={2000} rows={3} value={securityFindingSummary} onChange={(event) => setSecurityFindingSummary(event.target.value)} /></label>
                  <label>Recommended remediation<textarea aria-label="Finding recommendation" maxLength={2000} rows={3} value={securityFindingRecommendation} onChange={(event) => setSecurityFindingRecommendation(event.target.value)} /></label>
                  <small>Do not paste credentials, personal data, exploit payloads or raw logs. Common credential formats are rejected server-side; evidence is stored in local SQLite.</small>
                  {duplicateFindings.length > 0 && <div role="status"><p>An identical finding is already saved in this assessment. Review the existing record before making changes.</p>
                    {duplicateFindings.map(finding => <button type="button" key={finding.id} onClick={() => focusSecurityFinding(finding.id)}>View saved finding · {finding.state}</button>)}
                  </div>}
                  <button type="submit" disabled={!status.connected || securityBusy || duplicateFindings.length > 0 || !selectedSecurityAssessment.authorization_expires || selectedSecurityAssessment.authorization_expires <= Date.now() / 1000 || !securityFindingTitle.trim() || !securityFindingTarget || !securityFindingSource.trim() || !securityFindingSummary.trim() || !securityFindingRecommendation.trim()}>Save finding locally</button>
                </form>}
                <section aria-label="Security findings"><h3>Findings · {selectedSecurityAssessment.findings.length}</h3>{selectedSecurityAssessment.findings.map((finding) => <article className="candidate" id={`security-finding-${finding.id}`} tabIndex={-1} aria-label={`Finding: ${finding.title}`} key={finding.id}>
                  <strong>{finding.source.startsWith("Imported SARIF;") || finding.source.startsWith("Imported Bandit JSON;") ? "REPORTED " : ""}{finding.severity.toUpperCase()} · {finding.title}</strong><span>{finding.target} · {finding.source} · {finding.state}</span><p>{finding.summary}</p><p>Recommended action: {finding.recommendation}</p>
                  <GuardianFindingCorrection key={`correction-${finding.id}-${finding.updated}`} assessment={selectedSecurityAssessment} finding={finding} disabled={!status.connected || securityBusy} onRecorded={() => refreshSecurityAssessments(selectedSecurityAssessment.id)} />
                  <GuardianFindingHistory key={`history-${finding.id}-${finding.updated}`} assessment={selectedSecurityAssessment} findingId={finding.id} updated={finding.updated} disabled={!status.connected || securityBusy} carried={finding.source.startsWith("Carry-forward ")} onStage={stageGuardianTask} />
                  {selectedSecurityAssessment.state !== "closed" && ["open", "triaged", "remediation_approved"].includes(finding.state) && <GuardianTaskDraft key={`task-${finding.id}-${finding.updated}-${selectedSecurityAssessment.updated}`} assessment={selectedSecurityAssessment} finding={finding} disabled={!status.connected || securityBusy} onStage={stageGuardianTask} />}
                  {finding.remediation && <p>Remediation: {finding.remediation.owner} · due {finding.remediation.due_date || "not set"} · {finding.remediation.plan}{finding.remediation.verification_note ? (finding.remediation.verification_current ? " · Verification note recorded (user attested)" : " · Previous verification note is no longer current") : ""}</p>}
                  {finding.remediation?.due_change_reason && <p className="muted">Current due-date change reason: {finding.remediation.due_change_reason}</p>}
                  {!!finding.remediation_history?.length && <details><summary>Remediation changes · {finding.remediation_history.length} saved revision(s)</summary><p className="muted">Local owner edits only. A recorded note is user attested, not independent proof of a fix. The current plan is shown above; previous free text is omitted from this timeline.</p><ol>{finding.remediation_history.map((entry) => <li key={entry.revision}>Revision {entry.revision} · {new Date(entry.updated * 1000).toLocaleString()} · due {entry.due_date || "not set"} · {entry.changes.map((change) => change.replaceAll("_", " ")).join(", ") || "no field change"} · user-attested note {entry.user_attested_note_recorded ? "recorded" : "absent"}{entry.due_change_reason_recorded ? " · due-date change reason recorded" : ""}</li>)}</ol></details>}
                  {["triaged", "remediation_approved"].includes(finding.state) && selectedSecurityAssessment.state !== "closed" && <form className="council-form" key={`${finding.id}-${finding.updated}`} aria-label={`Remediation for ${finding.title}`} onSubmit={(event) => void saveSecurityRemediation(event, selectedSecurityAssessment, finding)}>
                    <label>Owner reference<input name="owner" aria-label="Remediation owner reference" maxLength={80} required readOnly={finding.state === "remediation_approved"} defaultValue={finding.remediation?.owner ?? ""} placeholder="Team, role or ticket ID" /></label>
                    <label>Due date<input name="due_date" aria-label="Remediation due date" type="date" readOnly={finding.state === "remediation_approved"} defaultValue={finding.remediation?.due_date ?? ""} /></label>
                    {finding.state === "triaged" && <label>Reason for changing saved due date<textarea name="due_change_reason" aria-label="Remediation due-date change reason" minLength={20} maxLength={300} rows={2} placeholder="Required only when changing a saved due date" /></label>}
                    <label>Remediation plan<textarea name="plan" aria-label="Remediation plan" maxLength={1000} required readOnly={finding.state === "remediation_approved"} defaultValue={finding.remediation?.plan ?? ""} /></label>
                    <GuardianRetestNote assessment={selectedSecurityAssessment} finding={finding} disabled={securityBusy || !status.connected} onRecorded={() => refreshSecurityAssessments(selectedSecurityAssessment.id)} />
                    <small>{finding.state === "remediation_approved" ? "The approved owner, due date and plan are locked. Withdraw approval before revising them. Record a fresh user-attested verification note before marking the finding fixed." : "Use a team or ticket reference; do not enter names, email addresses, credentials or raw logs. Save the owner and plan before approving remediation."}</small>
                    <button type="submit" disabled={securityBusy || !status.connected}>{finding.state === "remediation_approved" ? "Save verification note" : "Save remediation record"}</button>
                  </form>}
                  {finding.state === "open" && selectedSecurityAssessment.state !== "closed" && <button type="button" disabled={securityBusy} onClick={() => void changeSecurityFindingState(selectedSecurityAssessment, finding, "triaged")}>Mark reviewed</button>}
                  {finding.state === "triaged" && selectedSecurityAssessment.state !== "closed" && <SecurityPlanReview key={`plan-${finding.id}-${finding.updated}`} assessment={selectedSecurityAssessment} finding={finding} disabled={securityBusy || !status.connected} onConfirm={() => void changeSecurityFindingState(selectedSecurityAssessment, finding, "remediation_approved")} />}
                  {finding.state === "remediation_approved" && selectedSecurityAssessment.state !== "closed" && <button type="button" disabled={securityBusy} onClick={() => void changeSecurityFindingState(selectedSecurityAssessment, finding, "triaged")}>Withdraw plan approval for revision</button>}
                  {(["triaged", "remediation_approved"].includes(finding.state)) && selectedSecurityAssessment.state !== "closed" && <SecurityRiskReview
                    key={`risk-${finding.id}-${finding.updated}`} assessment={selectedSecurityAssessment} finding={finding} mode="accept"
                    disabled={securityBusy || !status.connected} onConfirm={(event) => acceptSecurityFindingRisk(event, selectedSecurityAssessment, finding)} />}
                  {finding.state === "accepted" && <p role="note">{finding.risk_acceptance ? `Owner-attested risk: ${finding.risk_acceptance.rationale} · review by ${finding.risk_acceptance.review_due_date}` : "Legacy accepted state has no recorded rationale or review date; reopen and review it."}</p>}
                  {finding.state === "accepted" && finding.risk_acceptance && <p className="muted">Owner reviews renewed: {finding.risk_acceptance.review_count ?? 0}. This acceptance does not verify or resolve the finding.</p>}
                  {finding.state === "accepted" && finding.risk_acceptance && selectedSecurityAssessment.state !== "closed" && <SecurityRiskReview
                    key={`risk-review-${finding.id}-${finding.updated}`} assessment={selectedSecurityAssessment} finding={finding} mode="renew"
                    disabled={securityBusy || !status.connected} onConfirm={(event) => renewSecurityFindingRisk(event, selectedSecurityAssessment, finding)} />}
                  {finding.state === "remediation_approved" && selectedSecurityAssessment.state !== "closed" && <SecurityFixReview key={`${finding.id}-${finding.updated}`} assessment={selectedSecurityAssessment} finding={finding} disabled={securityBusy || !status.connected} onConfirm={() => void changeSecurityFindingState(selectedSecurityAssessment, finding, "fixed")} />}
                  {(finding.state === "fixed" || finding.state === "accepted") && selectedSecurityAssessment.state !== "closed" && <form className="council-form" key={`reopen-${finding.id}-${finding.updated}`} aria-label={`Reopen ${finding.title}`} onSubmit={(event) => void reopenSecurityFinding(event, selectedSecurityAssessment, finding)}>
                    <strong>Reopen for review</strong>
                    <label>Reason category<select name="reopen_cause" aria-label={`Reopen category for ${finding.title}`} required><option value="suspected_regression">Suspected regression</option><option value="evidence_correction">Evidence correction</option><option value="risk_reassessment">Risk reassessment</option><option value="other">Other owner reason</option></select></label>
                    <label>Owner reason<textarea name="reopen_reason" aria-label={`Reopen reason for ${finding.title}`} minLength={20} maxLength={300} rows={2} required /></label>
                    <small>Do not enter credentials or personal contact details. The reason is screened and discarded; only its category and the fact that it was supplied are retained. Reopening does not independently verify a regression.</small>
                    <button type="submit" disabled={securityBusy || !status.connected}>Reopen finding</button>
                  </form>}
                </article>)}</section>
                <details><summary>Audit history · {selectedSecurityAssessment.events.length} events</summary><p className="muted">This list shows event types and times. Entered evidence and earlier plan text stay out of the timeline; the current finding is shown above.</p><ol>{selectedSecurityAssessment.events.map((entry, index) => <li key={`${entry.created}-${index}`}>{new Date(entry.created * 1000).toLocaleString()} · {securityAuditSummary(entry.kind)}</li>)}</ol></details>
              </>}
            </section>
            </details>
          </section>
  );
}
