import type { SecurityAssessment } from "./security-types";
import { parseGuardianScopeCoverage, type GuardianScopeCoverage } from "./guardian-scope-coverage";

const methods = new Set(["source_review", "dependency_review", "secret_review", "website_passive", "api_passive",
  "network_discovery", "container_review", "infrastructure_review", "ai_agent_review", "prompt_injection_review",
  "permission_review", "configuration_review", "report_import"]);
const id = /^[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}$/;
export const guardianScopeGapKey = (target: string, method: string) => JSON.stringify([target, method]);

function safeTarget(target: string): boolean {
  if (target === "workspace://current") return true;
  if (target.length > 253 || !/^https?:\/\/[a-z0-9.:[\]-]+$/.test(target)) return false;
  try {
    const url = new URL(target);
    return !!url.hostname && !url.username && !url.password && url.pathname === "/" && !url.search && !url.hash &&
      (url.protocol === "https:" || (url.protocol === "http:" && ["127.0.0.1", "[::1]"].includes(url.hostname)));
  } catch { return false; }
}

export function guardianScopeGapRows(coverage: GuardianScopeCoverage) {
  return coverage.rows.filter(row => !row.recorded || row.partial > 0 || row.unverified_imports > 0);
}

/** Produce an editable local planning draft from selected saved coverage rows only. */
export function guardianScopeGapDraft(assessment: SecurityAssessment, raw: unknown, keys: string[], now = Date.now() / 1000) {
  const coverage = parseGuardianScopeCoverage(raw, assessment);
  if (!Number.isFinite(now) || now <= 0 || !id.test(assessment.id) || !Number.isFinite(assessment.updated) || assessment.updated <= 0 ||
      !["authorised", "active", "paused"].includes(assessment.state) ||
      typeof assessment.authorization_expires !== "number" || !Number.isFinite(assessment.authorization_expires) ||
      assessment.authorization_expires <= now || !Array.isArray(keys) || keys.length < 1 || keys.length > 5 ||
      new Set(keys).size !== keys.length) throw new Error("Select one to five gaps in a currently authorised assessment.");
  const gaps = guardianScopeGapRows(coverage);
  const selected = keys.map(key => {
    const matches = gaps.filter(row => guardianScopeGapKey(row.target, row.method) === key);
    if (matches.length !== 1 || !safeTarget(matches[0].target) || !methods.has(matches[0].method)) {
      throw new Error("A selected scope row is invalid or changed.");
    }
    return matches[0];
  });
  const text = ["Prepare a local defensive assessment coverage plan for owner review.",
    `Saved assessment ID: ${assessment.id}`,
    ...selected.map((row, index) => `${index + 1}. ${row.target} · ${row.method} · ${row.recorded} saved activity, ${row.partial} partial, ${row.unverified_imports} unverified import(s).`),
    "For each selected scope item, identify what evidence is missing, propose a bounded manual review and name the approval needed. Saved activity does not prove coverage or security. Do not run scanners, contact targets, change authorisation or modify findings."
  ].join("\n");
  if (text.length > 2000) throw new Error("Select fewer scope items for the task draft.");
  return { text, revision: JSON.stringify([assessment.id, assessment.updated, assessment.state, assessment.authorization_expires, selected]) };
}
