import { useState } from "react";
import { invoke } from "@tauri-apps/api/core";
import { WorkforceTrialRatingCorrection } from "./WorkforceTrialRatingCorrection";
import { WorkforceTrialComparison } from "./WorkforceTrialComparison";
import { WorkforceTrialResultDifference } from "./WorkforceTrialResultDifference";
import { WorkforceCorroboration } from "./WorkforceCorroboration";
import { WorkforceTrialResultPages } from "./WorkforceTrialResultPages";

type Side = "baseline" | "candidate";
type Plan = { proposal_id: string; source_revision: string; evidence_sha256: string; route_sha256: string; review_sha256: string;
  provider: string; model: string; baseline: string; candidate: string; test_case: string;
  request_limit: number; token_limit: number; output_limit: number; prior_attempts?: Array<{ trial_id: string; sides: Record<Side, Measurement> }> };
type Measurement = { state: string; duration_seconds: number | null; reported_tokens: number | null; result_sha256: string | null };
type Status = { state: string; trial_id?: string; provider?: string; model?: string;
  sides?: Record<Side, Measurement>; ratings?: Record<Side, number> | null; attempt_count?: number; max_attempts?: number;
  can_retire?: boolean; rating_corrections?: number; history?: Array<{ trial_id: string; state: string; retired: boolean; sides: Record<Side, Measurement> }> };
type Retirement = { trial_id: string; snapshot_sha256: string; attempt_count: number; max_attempts: number;
  summary: Status };
type Review = { summary: Status; snapshot_sha256: string; results: Record<Side, string> | null; result_lengths: Record<Side, number> };
type Tradeoff = "quality" | "duration" | "tokens";
type Approval = { review: { review_sha256: string; evidence_sha256: string; trial_id: string; snapshot_sha256: string;
  ratings: Record<Side, number>; observed_tradeoffs: Tradeoff[];
  measurements: Record<Side, Pick<Measurement, "duration_seconds" | "reported_tokens">>;
  corroboration?: { state: "rated" | "retired"; ratings?: Record<Side, number> } }; results: Record<Side, string> | null; result_lengths: Record<Side, number> };
const sides: Side[] = ["baseline", "candidate"];
const tradeoffs: Tradeoff[] = ["quality", "duration", "tokens"];
const digest = (value: unknown) => typeof value === "string" && /^[a-f0-9]{64}$/.test(value);

export function WorkforceTrial({ proposalId, onApproved }: { proposalId: string; onApproved: () => void }) {
  const [testCase, setTestCase] = useState("");
  const [plan, setPlan] = useState<Plan>();
  const [status, setStatus] = useState<Status>();
  const [review, setReview] = useState<Review>();
  const [confirmed, setConfirmed] = useState(false);
  const [rated, setRated] = useState(false);
  const [ratings, setRatings] = useState<Record<Side, number>>({ baseline: 0, candidate: 0 });
  const [retirement, setRetirement] = useState<Retirement>();
  const [retireConfirmed, setRetireConfirmed] = useState(false);
  const [approval, setApproval] = useState<Approval>();
  const [resultsReady, setResultsReady] = useState(false);
  const [approvalResultsReady, setApprovalResultsReady] = useState(false);
  const [approvalConfirmed, setApprovalConfirmed] = useState(false);
  const [acknowledged, setAcknowledged] = useState<Tradeoff[]>([]);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");
  const request = <T,>(body: Record<string, unknown>) =>
    invoke<T>("backend_workforce_trial", { id: proposalId, body });
  async function run(action: () => Promise<void>) {
    if (busy) return;
    setBusy(true); setNotice("");
    try { await action(); }
    catch { setPlan(undefined); setReview(undefined); setRetirement(undefined); setRetireConfirmed(false); setConfirmed(false); setRated(false);
      setApproval(undefined); setApprovalConfirmed(false); setAcknowledged([]);
      setNotice("The trial or its evidence is unavailable or changed. Refresh and review again."); }
    finally { setBusy(false); }
  }
  async function preview() {
    const p = await request<Plan>({ action: "preview", test_case: testCase });
    if (p.proposal_id !== proposalId || !digest(p.review_sha256) || !digest(p.evidence_sha256) || !digest(p.route_sha256) ||
        p.request_limit !== 2 || p.output_limit !== 512 || p.token_limit !== 32768) throw new Error();
    setPlan(p); setConfirmed(false);
  }
  async function start() {
    if (!plan || !confirmed) return;
    await request({ action: "start", test_case: plan.test_case, review_sha256: plan.review_sha256, confirmed: true });
    setPlan(undefined); setConfirmed(false);
    setStatus(await request<Status>({ action: "status" }));
    setNotice("Two bounded evaluations were queued. No instruction was applied.");
  }
  async function refresh() {
    setReview(undefined); setRated(false);
    setApproval(undefined); setApprovalConfirmed(false); setAcknowledged([]);
    setStatus(await request<Status>({ action: "status" }));
  }
  async function previewApproval() {
    const a = await request<Approval>({ action: "approval_preview" });
    if (!digest(a.review.review_sha256) || !digest(a.review.evidence_sha256) || !digest(a.review.snapshot_sha256) ||
        a.review.trial_id !== status?.trial_id || !(a.results ? sides.every(s => typeof a.results?.[s] === "string") :
          sides.every(s => Number.isSafeInteger(a.result_lengths?.[s]) && a.result_lengths[s] >= 0 && a.result_lengths[s] <= 64000)) ||
        !Array.isArray(a.review.observed_tradeoffs) ||
        JSON.stringify(a.review.observed_tradeoffs) !== JSON.stringify(tradeoffs.filter(t => a.review.observed_tradeoffs.includes(t))) ||
        !sides.every(s => a.review.measurements?.[s] && ["duration_seconds", "reported_tokens"].every(k => {
          const v = a.review.measurements[s][k as "duration_seconds" | "reported_tokens"];
          return v === null || typeof v === "number" && Number.isFinite(v) && v >= 0;
        }))) throw new Error();
    setApproval(a); setApprovalResultsReady(false); setApprovalConfirmed(false); setAcknowledged([]);
  }
  async function approve() {
    if (!approval || !approvalConfirmed || !approval.results && !approvalResultsReady || !approval.review.observed_tradeoffs.every(t => acknowledged.includes(t))) return;
    const result = await request<{ state: string }>({ action: "approve", review_sha256: approval.review.review_sha256, confirmed: true,
      acknowledged_tradeoffs: approval.review.observed_tradeoffs.filter(t => acknowledged.includes(t)) });
    if (result.state !== "approved") throw new Error();
    setApproval(undefined); setApprovalConfirmed(false); setAcknowledged([]);
    setNotice("Proposal approved against this trial. Applying the instruction remains a separate action.");
    onApproved();
  }
  async function inspect() {
    const r = await request<Review>({ action: "review" });
    if (!digest(r.snapshot_sha256) || !(r.results ? sides.every(s => typeof r.results?.[s] === "string") :
        sides.every(s => Number.isSafeInteger(r.result_lengths?.[s]) && r.result_lengths[s] >= 0 && r.result_lengths[s] <= 64000))) throw new Error();
    setReview(r); setResultsReady(false); setRatings({ baseline: 0, candidate: 0 }); setRated(false);
  }
  async function save() {
    if (!review || !rated || !review.results && !resultsReady || !sides.every(s => ratings[s] >= 1 && ratings[s] <= 5)) return;
    const s = await request<Status>({ action: "rate", snapshot_sha256: review.snapshot_sha256, ratings, confirmed: true });
    setStatus(s); setReview(undefined); setRated(false);
    setNotice("Quality ratings recorded. Approval and application remain separate.");
  }
  async function previewRetirement() {
    const r = await request<Retirement>({ action: "retire_preview" });
    if (!digest(r.snapshot_sha256) || r.trial_id !== status?.trial_id || !r.summary.can_retire && r.summary.state !== "settled") throw new Error();
    setRetirement(r); setRetireConfirmed(false);
  }
  async function retire() {
    if (!retirement || !retireConfirmed) return;
    const r = await request<{ state: string; trial_id: string }>({ action: "retire", snapshot_sha256: retirement.snapshot_sha256, confirmed: true });
    if (r.state !== "retired" || r.trial_id !== retirement.trial_id) throw new Error();
    setRetirement(undefined); setRetireConfirmed(false); setReview(undefined); setRated(false);
    setStatus(await request<Status>({ action: "status" }));
    setNotice("Incomplete trial retired. Its usage remains in history. A new evaluation requires separate approval.");
  }
  return <section className="candidate" aria-label="Controlled specialist evaluation">
    <h5>Controlled specialist evaluation</h5>
    <p className="muted">Compare the saved source and proposed instructions using the same local test case.
      Starting sends both cases to the selected verified Strict Free provider and saves results locally.
      Tools and delegation are disabled. Ratings are your judgement and do not approve or apply changes.</p>
    <button type="button" disabled={busy} onClick={() => void run(refresh)}>Check trial status</button>
    {(!status || status.state === "none" || status.state === "retired" && (status.attempt_count ?? 3) < (status.max_attempts ?? 3)) && <div>
      <label>Non-sensitive test case
        <textarea maxLength={1500} value={testCase} disabled={busy} onChange={e => {
          setTestCase(e.target.value); setPlan(undefined); setConfirmed(false);
        }} />
      </label>
      <button type="button" disabled={busy || testCase.trim().length < 8} onClick={() => void run(preview)}>Preview evaluation</button>
    </div>}
    {plan && <div>
      <p>Route {plan.provider} · {plan.model}. Up to {plan.request_limit} requests, {plan.output_limit} output tokens per request,
        {plan.token_limit} shared estimated tokens.</p>
      <p>Route fingerprint <code>{plan.route_sha256}</code></p>
      <p>Source revision <code>{plan.source_revision}</code> · evidence <code>{plan.evidence_sha256}</code></p>
      <h6>Source instruction</h6><pre>{plan.baseline}</pre>
      <h6>Proposed instruction</h6><pre>{plan.candidate}</pre>
      <h6>Test case</h6><pre>{plan.test_case}</pre>
      {!!plan.prior_attempts?.length && <section aria-label="Previous evaluation usage">
        <h6>Previous attempts</h6>
        {plan.prior_attempts.map(attempt => <p key={attempt.trial_id}>{sides.map(side =>
          `${side}: ${attempt.sides[side].reported_tokens ?? "unknown"} reported tokens`).join(" · ")}</p>)}
        <p>These attempts remain recorded. A new attempt may consume additional resources.</p>
      </section>}
      <label><input type="checkbox" checked={confirmed} disabled={busy} onChange={e => setConfirmed(e.target.checked)} />
        I approve these two tool-free requests to this provider.</label>
      <button type="button" disabled={busy || !confirmed} onClick={() => void run(start)}>Run controlled evaluation</button>
      <button type="button" disabled={busy} onClick={() => { setPlan(undefined); setConfirmed(false); }}>Cancel review</button>
    </div>}
    {status && status.state !== "none" && <div>
      <p>Trial {status.state} · {status.provider} · {status.model}</p>
      {status.attempt_count !== undefined && <p>Attempt {status.attempt_count} of {status.max_attempts}. Each new attempt requires fresh approval.</p>}
      {status.sides && <table><thead><tr><th>Version</th><th>State</th><th>Execution time</th><th>Reported tokens</th></tr></thead>
        <tbody>{sides.map(s => <tr key={s}><th>{s}</th><td>{status.sides?.[s].state}</td>
          <td>{status.sides?.[s].duration_seconds?.toFixed(2) ?? "Unavailable"} s</td>
          <td>{status.sides?.[s].reported_tokens ?? "Unavailable"}</td></tr>)}</tbody></table>}
      {status.state === "settled" && !status.can_retire && <button type="button" disabled={busy} onClick={() => void run(inspect)}>Review results and rate quality</button>}
      {status.can_retire && <button type="button" disabled={busy} onClick={() => void run(previewRetirement)}>Review incomplete trial retirement</button>}
      {status.history && <section aria-label="Trial attempt history"><h6>Attempt history</h6>
        <ol>{status.history.map(attempt => <li key={attempt.trial_id}>{attempt.retired ? "Retired" : "Current"} · {attempt.state} ·
          {sides.map(side => <span key={side}> {side}: {attempt.sides[side].state}, {attempt.sides[side].reported_tokens ?? "unknown"} reported tokens. </span>)}
        </li>)}</ol><p>Unknown usage remains unknown. Retiring does not refund or erase previous requests.</p></section>}
      {status.ratings && <p>Owner quality ratings · source {status.ratings.baseline}/5 · proposed {status.ratings.candidate}/5</p>}
      {status.state === "rated" && <button type="button" disabled={busy} onClick={() => void run(previewApproval)}>
        Review trial for proposal approval</button>}
      {status.state === "rated" && status.trial_id && <WorkforceTrialRatingCorrection
        key={`${status.trial_id}:${status.rating_corrections ?? 0}`} proposalId={proposalId}
        trialId={status.trial_id} onRecorded={refresh} />}
      {status.state === "rated" && status.trial_id && <WorkforceTrialComparison
        key={`comparison:${status.trial_id}:${status.rating_corrections ?? 0}`} proposalId={proposalId} trialId={status.trial_id} />}
    </div>}
    {approval && <section aria-label="Controlled trial approval">
      <p>Review the exact results and ratings before approving the proposal. This does not apply the instruction.</p>
      {approval.results ? <>{sides.map(s => <div key={s}><h6>{s} result · {approval.review.ratings[s]}/5</h6><pre>{approval.results?.[s]}</pre></div>)}
        <WorkforceTrialResultDifference source={approval.results.baseline} proposed={approval.results.candidate} /></> :
        <WorkforceTrialResultPages key={approval.review.snapshot_sha256} proposalId={proposalId} snapshot={approval.review.snapshot_sha256}
          lengths={approval.result_lengths} onReady={() => setApprovalResultsReady(true)} />}
      <table><thead><tr><th>Version</th><th>Elapsed time</th><th>Reported tokens</th></tr></thead>
        <tbody>{sides.map(s => <tr key={s}><th>{s}</th>
          <td>{approval.review.measurements[s].duration_seconds?.toFixed(2) ?? "Unavailable"} s</td>
          <td>{approval.review.measurements[s].reported_tokens ?? "Unavailable"}</td></tr>)}</tbody></table>
      <p>One case provides an observation. Timing can vary between runs.</p>
      {approval.review.corroboration && <p>Second case: {approval.review.corroboration.state}
        {approval.review.corroboration.ratings && ` · source ${approval.review.corroboration.ratings.baseline}/5 · proposed ${approval.review.corroboration.ratings.candidate}/5`}.
        Review the separate corroboration panel for its evidence.</p>}
      {approval.review.observed_tradeoffs.map(t => <label key={t}><input type="checkbox"
        checked={acknowledged.includes(t)} disabled={busy} onChange={e => setAcknowledged(old =>
          e.target.checked ? [...old, t] : old.filter(item => item !== t))} />
        {t === "quality" ? "I accept the lower proposed quality rating." :
          t === "duration" ? "I accept the longer observed execution time." : "I accept the higher reported token use."}</label>)}
      <p>Proposal evidence <code>{approval.review.evidence_sha256}</code></p>
      <label><input type="checkbox" checked={approvalConfirmed} disabled={busy} onChange={e => setApprovalConfirmed(e.target.checked)} />
        I approve this proposal using the reviewed trial evidence.</label>
      <button type="button" disabled={busy || !approvalConfirmed || !approval.results && !approvalResultsReady || !approval.review.observed_tradeoffs.every(t => acknowledged.includes(t))} onClick={() => void run(approve)}>Approve proposal</button>
      <button type="button" disabled={busy} onClick={() => { setApproval(undefined); setApprovalConfirmed(false); setAcknowledged([]); }}>Cancel approval</button>
    </section>}
    {status?.state === "rated" && <WorkforceCorroboration proposalId={proposalId} onChanged={() => {
      setApproval(undefined); setApprovalConfirmed(false); setAcknowledged([]);
    }} />}
    {retirement && <section aria-label="Confirm trial retirement">
      <p>Retire this incomplete or superseded trial? Its results and usage remain recorded. No new requests will start.</p>
      {sides.map(side => <p key={side}>{side} · {retirement.summary.sides?.[side].state} · {retirement.summary.sides?.[side].reported_tokens ?? "unknown"} reported tokens</p>)}
      <label><input type="checkbox" checked={retireConfirmed} disabled={busy} onChange={e => setRetireConfirmed(e.target.checked)} />
        I reviewed the incomplete evidence and understand a retry requires separate approval.</label>
      <button type="button" disabled={busy || !retireConfirmed} onClick={() => void run(retire)}>Retire without retrying</button>
      <button type="button" disabled={busy} onClick={() => { setRetirement(undefined); setRetireConfirmed(false); }}>Cancel retirement</button>
    </section>}
    {review && <div>
      {review.results ? <WorkforceTrialResultDifference source={review.results.baseline} proposed={review.results.candidate} /> :
        <WorkforceTrialResultPages key={review.snapshot_sha256} proposalId={proposalId} snapshot={review.snapshot_sha256}
          lengths={review.result_lengths} onReady={() => setResultsReady(true)} />}
      {sides.map(s => <div key={s}><h6>{s} result</h6>{review.results && <pre>{review.results[s]}</pre>}
        <label>Quality rating for {s} <select value={ratings[s]} disabled={busy} onChange={e =>
          setRatings(old => ({ ...old, [s]: Number(e.target.value) }))}>
          <option value={0}>Select rating</option>{[1, 2, 3, 4, 5].map(n => <option key={n} value={n}>{n}</option>)}
        </select></label></div>)}
      <label><input type="checkbox" checked={rated} disabled={busy} onChange={e => setRated(e.target.checked)} />
        I reviewed these exact results.</label>
      <button type="button" disabled={busy || !rated || !review.results && !resultsReady || sides.some(s => !ratings[s])} onClick={() => void run(save)}>Record quality ratings</button>
    </div>}
    <p role="status">{notice}</p>
  </section>;
}
