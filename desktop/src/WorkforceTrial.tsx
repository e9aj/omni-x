import { useState } from "react";
import { invoke } from "@tauri-apps/api/core";

type Side = "baseline" | "candidate";
type Plan = { proposal_id: string; source_revision: string; evidence_sha256: string; route_sha256: string; review_sha256: string;
  provider: string; model: string; baseline: string; candidate: string; test_case: string;
  request_limit: number; token_limit: number; output_limit: number };
type Measurement = { state: string; duration_seconds: number | null; reported_tokens: number | null; result_sha256: string | null };
type Status = { state: string; trial_id?: string; provider?: string; model?: string;
  sides?: Record<Side, Measurement>; ratings?: Record<Side, number> | null };
type Review = { summary: Status; snapshot_sha256: string; results: Record<Side, string> };
const sides: Side[] = ["baseline", "candidate"];
const digest = (value: unknown) => typeof value === "string" && /^[a-f0-9]{64}$/.test(value);

export function WorkforceTrial({ proposalId }: { proposalId: string }) {
  const [testCase, setTestCase] = useState("");
  const [plan, setPlan] = useState<Plan>();
  const [status, setStatus] = useState<Status>();
  const [review, setReview] = useState<Review>();
  const [confirmed, setConfirmed] = useState(false);
  const [rated, setRated] = useState(false);
  const [ratings, setRatings] = useState<Record<Side, number>>({ baseline: 0, candidate: 0 });
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");
  const request = <T,>(body: Record<string, unknown>) =>
    invoke<T>("backend_workforce_trial", { id: proposalId, body });
  async function run(action: () => Promise<void>) {
    if (busy) return;
    setBusy(true); setNotice("");
    try { await action(); }
    catch { setPlan(undefined); setReview(undefined); setConfirmed(false); setRated(false);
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
    setStatus(await request<Status>({ action: "status" }));
  }
  async function inspect() {
    const r = await request<Review>({ action: "review" });
    if (!digest(r.snapshot_sha256) || !sides.every(s => typeof r.results[s] === "string")) throw new Error();
    setReview(r); setRatings({ baseline: 0, candidate: 0 }); setRated(false);
  }
  async function save() {
    if (!review || !rated || !sides.every(s => ratings[s] >= 1 && ratings[s] <= 5)) return;
    const s = await request<Status>({ action: "rate", snapshot_sha256: review.snapshot_sha256, ratings, confirmed: true });
    setStatus(s); setReview(undefined); setRated(false);
    setNotice("Quality ratings recorded. Approval and application remain separate.");
  }
  return <section className="candidate" aria-label="Controlled specialist evaluation">
    <h5>Controlled specialist evaluation</h5>
    <p className="muted">Compare the saved source and proposed instructions using the same local test case.
      Starting sends both cases to the selected verified Strict Free provider and saves results locally.
      Tools and delegation are disabled. Ratings are your judgement and do not approve or apply changes.</p>
    <button type="button" disabled={busy} onClick={() => void run(refresh)}>Check trial status</button>
    {(!status || status.state === "none") && <div>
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
      <label><input type="checkbox" checked={confirmed} disabled={busy} onChange={e => setConfirmed(e.target.checked)} />
        I approve these two tool-free requests to this provider.</label>
      <button type="button" disabled={busy || !confirmed} onClick={() => void run(start)}>Run controlled evaluation</button>
      <button type="button" disabled={busy} onClick={() => { setPlan(undefined); setConfirmed(false); }}>Cancel review</button>
    </div>}
    {status && status.state !== "none" && <div>
      <p>Trial {status.state} · {status.provider} · {status.model}</p>
      {status.sides && <table><thead><tr><th>Version</th><th>State</th><th>Execution time</th><th>Reported tokens</th></tr></thead>
        <tbody>{sides.map(s => <tr key={s}><th>{s}</th><td>{status.sides?.[s].state}</td>
          <td>{status.sides?.[s].duration_seconds?.toFixed(2) ?? "Unavailable"} s</td>
          <td>{status.sides?.[s].reported_tokens ?? "Unavailable"}</td></tr>)}</tbody></table>}
      {status.state === "settled" && <button type="button" disabled={busy} onClick={() => void run(inspect)}>Review results and rate quality</button>}
      {status.ratings && <p>Owner quality ratings · source {status.ratings.baseline}/5 · proposed {status.ratings.candidate}/5</p>}
    </div>}
    {review && <div>
      {sides.map(s => <div key={s}><h6>{s} result</h6><pre>{review.results[s]}</pre>
        <label>Quality rating for {s} <select value={ratings[s]} disabled={busy} onChange={e =>
          setRatings(old => ({ ...old, [s]: Number(e.target.value) }))}>
          <option value={0}>Select rating</option>{[1, 2, 3, 4, 5].map(n => <option key={n} value={n}>{n}</option>)}
        </select></label></div>)}
      <label><input type="checkbox" checked={rated} disabled={busy} onChange={e => setRated(e.target.checked)} />
        I reviewed these exact results.</label>
      <button type="button" disabled={busy || !rated || sides.some(s => !ratings[s])} onClick={() => void run(save)}>Record quality ratings</button>
    </div>}
    <p role="status">{notice}</p>
  </section>;
}
