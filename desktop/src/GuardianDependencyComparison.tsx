import { useState } from "react";
import { invoke } from "@tauri-apps/api/core";
import type { SecurityAssessment } from "./security-types";
import { parseDependencyComparison, type DependencyComparison } from "./guardian-dependency-comparison";

export function GuardianDependencyComparison({ assessment, path, disabled }: {
  assessment: SecurityAssessment; path: string; disabled: boolean;
}) {
  const [result, setResult] = useState<{ data: DependencyComparison; lock: boolean }>();
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");
  const selected = path.trim().replaceAll("\\", "/");
  const allowed = !disabled && !!selected && assessment.engagement === "internal" &&
    assessment.targets.length === 1 && assessment.targets[0] === "workspace://current" &&
    assessment.methods.includes("dependency_review") && ["authorised", "active"].includes(assessment.state) &&
    !!assessment.authorization_expires && assessment.authorization_expires > Date.now() / 1000;
  async function compare(lock: boolean) {
    if (!allowed || busy || lock && selected.split("/").at(-1)?.toLowerCase() !== "package.json") return;
    setBusy(true); setResult(undefined); setNotice("");
    try {
      const raw = await invoke<unknown>("backend_security_workspace", {
        action: "dependency_review", assessmentId: assessment.id, findingId: null,
        payload: { path: selected, mode: lock ? "compare_lockfile" : "compare" },
      });
      setResult({ data: parseDependencyComparison(raw, selected, lock), lock });
    } catch { setNotice("Comparison could not be verified. Check the current authorisation and saved review for this exact path."); }
    finally { setBusy(false); }
  }
  return <section className="candidate" aria-label="Review saved dependency evidence">
    <h4>Compare with saved dependency evidence</h4>
    <p>Read the selected local file against its latest saved review. No packages are installed or queried.</p>
    <button type="button" disabled={!allowed || busy} onClick={() => void compare(false)}>Compare manifest</button>
    {selected.split("/").at(-1)?.toLowerCase() === "package.json" &&
      <button type="button" disabled={!allowed || busy} onClick={() => void compare(true)}>Compare manifest and neighbouring lockfile</button>}
    {result && result.data.path === selected && <div>
      <p>{result.data.status === "unchanged" ? "Saved and current evidence match." : "Evidence changed. Owner review is required."}</p>
      <p>Saved manifest SHA-256 <code>{result.data.baseline_sha256}</code></p>
      <p>Current manifest SHA-256 <code>{result.data.current_sha256}</code></p>
      {result.lock && <><p>Saved lockfile SHA-256 <code>{result.data.baseline_lock_sha256}</code></p>
        <p>Current lockfile SHA-256 <code>{result.data.current_lock_sha256}</code></p></>}
      <p>Heuristic signals · saved {result.data.baseline_candidate_count}, current {result.data.current_candidate_count}</p>
      {(result.data.baseline_truncated || result.data.current_truncated) && <p>At least one saved signal list was capped at 50.</p>}
      <p className="muted">Point-in-time comparison. This does not verify package integrity, vulnerabilities or a fix, and changes no finding state.</p>
    </div>}
    {notice && <p role="status">{notice}</p>}
  </section>;
}
