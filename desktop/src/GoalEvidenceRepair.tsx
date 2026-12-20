import { useState } from "react";
import { invoke } from "@tauri-apps/api/core";
import GoalSpecialistInspection from "./GoalSpecialistInspection";

type Page = { goal_id: string; step_id: string; job_id: string; result_sha256: string; offset: number;
  total_characters: number; text: string; next_offset: number | null;
  tree: { status: "settled" | "pending" | "failed" | "unavailable"; review_sha256: string | null; tasks: Array<{ id: string; state: string }> } };
type Receipt = { goal_id: string; step_id: string; job_id: string; step_index: number; result_sha256: string;
  excerpt: string; evidence: string; previous_result_sha256: string; review_sha256: string; specialist_tree_sha256: string;
  specialist_tree_status: "settled" | "failed"; automatic_check_sha256?: string };

export default function GoalEvidenceRepair({ goalId, stepId, jobId, index, disabled, onSaved }: {
  goalId: string; stepId: string; jobId: string; index: number; disabled: boolean; onSaved: (goal: unknown) => void;
}) {
  const [page, setPage] = useState<Page | null>(null);
  const [reviewedThrough, setReviewedThrough] = useState(0);
  const [excerpt, setExcerpt] = useState("");
  const [evidence, setEvidence] = useState("");
  const [receipt, setReceipt] = useState<Receipt | null>(null);
  const [confirmed, setConfirmed] = useState(false);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");
  function clearReview() { setReceipt(null); setConfirmed(false); }
  async function load(offset = 0, digest?: string) {
    if (disabled || busy) return;
    setBusy(true); setNotice(""); clearReview(); setExcerpt("");
    try {
      const value = await invoke<Page>("backend_goal_result_review", { id: goalId, stepId, jobId, offset, expectedSha256: digest ?? null });
      if (value.goal_id !== goalId || value.step_id !== stepId || value.job_id !== jobId || value.offset !== offset ||
          !/^[a-f0-9]{64}$/.test(value.result_sha256) || digest && value.result_sha256 !== digest ||
          typeof value.text !== "string" || !value.text || !Number.isSafeInteger(value.total_characters) || value.total_characters <= offset ||
          !value.tree || !["settled", "pending", "failed", "unavailable"].includes(value.tree.status) ||
          !Array.isArray(value.tree.tasks) || value.tree.tasks.length > 128 ||
          value.next_offset !== null && (!Number.isSafeInteger(value.next_offset) || value.next_offset <= offset || value.next_offset >= value.total_characters)) throw new Error("Result page changed or is unavailable.");
      setPage(value);
      if (!digest) setReviewedThrough(value.next_offset ?? value.total_characters);
      else setReviewedThrough((through) => offset <= through ? Math.max(through, value.next_offset ?? value.total_characters) : through);
    } catch (error) { setPage(null); setNotice(String(error)); }
    finally { setBusy(false); }
  }
  const shortResult = !!page && page.total_characters < 8;
  const cited = shortResult ? excerpt : excerpt.trim();
  const valid = !!page && ["settled", "failed"].includes(page.tree.status) && reviewedThrough >= page.total_characters &&
    (shortResult ? cited === page.text && !!cited.trim() : cited.length >= 8 && cited.length <= 500 && page.text.includes(cited)) &&
    evidence.trim().length >= 20 && evidence.trim().length <= 2000;
  async function review(save: boolean) {
    if (disabled || busy || !valid || !page || save && (!receipt || !confirmed)) return;
    const body = { action: save ? "save" : "preview", goal_id: goalId, step_index: index, step_id: stepId, job_id: jobId,
      result_sha256: page.result_sha256, excerpt: cited, evidence: evidence.trim(),
      ...(save && receipt ? { review_sha256: receipt.review_sha256, confirmed: true } : {}) };
    setBusy(true); setNotice("");
    try {
      if (save) {
        const result = await invoke<{ goal: { id: string; state: string; steps: Array<{ id: string; result_binding?: { result_sha256: string } }> }; continued: boolean }>("backend_goal_evidence_repair", { requestBody: body });
        if (result.goal.id !== goalId || result.continued !== false || !["paused", "completed"].includes(result.goal.state) ||
            result.goal.steps[index]?.id !== stepId || result.goal.steps[index]?.result_binding?.result_sha256 !== page.result_sha256) throw new Error("Saved evidence was not confirmed. Reload the goal.");
        onSaved(result.goal); setPage(null); setEvidence(""); setExcerpt(""); clearReview(); setNotice("Evidence re-reviewed. No task was started.");
      } else {
        const result = await invoke<Receipt>("backend_goal_evidence_repair", { requestBody: body });
        if (result.goal_id !== goalId || result.step_id !== stepId || result.job_id !== jobId || result.step_index !== index ||
            result.result_sha256 !== page.result_sha256 || result.excerpt !== cited || result.evidence !== evidence.trim() ||
            !/^[a-f0-9]{64}$/.test(result.specialist_tree_sha256) ||
            result.specialist_tree_sha256 !== page.tree.review_sha256 || result.specialist_tree_status !== page.tree.status ||
            result.automatic_check_sha256 !== undefined && !/^[a-f0-9]{64}$/.test(result.automatic_check_sha256) ||
            !/^[a-f0-9]{64}$/.test(result.review_sha256) || !/^[a-f0-9]{64}$/.test(result.previous_result_sha256)) throw new Error("Invalid evidence preview.");
        setReceipt(result);
      }
    } catch (error) { clearReview(); setNotice(String(error)); }
    finally { setBusy(false); }
  }
  return <details className="candidate">
    <summary>Re-review changed evidence · milestone {index + 1}</summary>
    <p>Review the current saved result, settled specialist tree and implications for later work. Earlier evidence is retained in the local history. An automatic check must remain unchanged and still match. No task will resume.</p>
    <fieldset disabled={disabled || busy}>
      <legend>Exact saved result</legend>
      <button type="button" onClick={() => void load()}>Load current result</button>
      {page && <>
        <p>SHA-256 <code>{page.result_sha256}</code> · offset {page.offset} of {page.total_characters}</p>
        <p className="muted">Result pages presented through character {reviewedThrough} of {page.total_characters}. Review every page before previewing.</p>
        <textarea aria-label="Current saved result" readOnly rows={8} value={page.text} />
        {page.tree.status === "failed" && <p role="alert">The specialist tree contains failed or cancelled tasks. Review their effects before accepting the revised evidence.</p>}
        {page.tree.status === "failed" && typeof page.tree.review_sha256 === "string" && /^[a-f0-9]{64}$/.test(page.tree.review_sha256) &&
          <GoalSpecialistInspection key={page.tree.review_sha256} goalId={goalId} stepId={stepId} jobId={jobId}
            treeSha256={page.tree.review_sha256} disabled={disabled || busy} />}
        <button type="button" disabled={!page.offset} onClick={() => void load(Math.max(0, page.offset - 4000), page.result_sha256)}>Previous result page</button>
        <button type="button" disabled={page.next_offset === null} onClick={() => { if (page.next_offset !== null) void load(page.next_offset, page.result_sha256); }}>Next result page</button>
        {shortResult && <button type="button" onClick={() => { setExcerpt(page.text); clearReview(); }}>Use complete short result as excerpt</button>}
        <label>Literal excerpt on this page<input value={excerpt} maxLength={500} onChange={(event) => { setExcerpt(event.target.value); clearReview(); }} /></label>
        <label>New owner evidence<textarea value={evidence} maxLength={2000} onChange={(event) => { setEvidence(event.target.value); clearReview(); }} /></label>
        <button type="button" disabled={!valid} onClick={() => void review(false)}>Preview re-review</button>
        {receipt && <section aria-label="Exact evidence re-review">
          <p>Previous result <code>{receipt.previous_result_sha256}</code> → current result <code>{receipt.result_sha256}</code></p>
          <p>Reviewed specialist tree <code>{receipt.specialist_tree_sha256}</code></p>
          {receipt.automatic_check_sha256 && <p>The unchanged automatic content check still matches. Check SHA-256 <code>{receipt.automatic_check_sha256}</code></p>}
          <p>Excerpt: {receipt.excerpt}</p><p>Owner evidence: {receipt.evidence}</p>
          <label><input type="checkbox" checked={confirmed} onChange={(event) => setConfirmed(event.target.checked)} /> I reviewed the changed result, specialist tree{receipt.specialist_tree_status === "failed" ? " including incomplete tasks" : ""}, and effect on later work.</label>
          <button type="button" disabled={!confirmed} onClick={() => void review(true)}>Save reviewed evidence without resuming</button>
          <button type="button" onClick={clearReview}>Discard preview</button>
        </section>}
      </>}
    </fieldset>
    {notice && <p role="status">{notice}</p>}
  </details>;
}
