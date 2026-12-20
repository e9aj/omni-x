import { useState } from "react";
import { invoke } from "@tauri-apps/api/core";
import { CorroborationRatingCorrection } from "./CorroborationRatingCorrection";
import { WorkforceTrialResultPages } from "./WorkforceTrialResultPages";

type Side = "baseline" | "candidate";
type Pair = Record<Side, number>;
type Measurement = { state: string; duration_seconds: number | null; reported_tokens: number | null };
type Status = { state: string; snapshot_sha256?: string; summary?: { trial_id: string; sides: Record<Side, Measurement> }; ratings?: Pair; can_retire?: boolean };
type Plan = { proposal_id: string; provider: string; model: string; test_case: string; baseline: string; candidate: string;
  request_limit: number; token_limit: number; output_limit: number; review_sha256: string; primary_review_sha256: string };
const sides: Side[] = ["baseline", "candidate"];
const digest = (v: unknown) => typeof v === "string" && /^[0-9a-f]{64}$/.test(v);

export function WorkforceCorroboration({ proposalId, onChanged }: { proposalId: string; onChanged: () => void }) {
  const [status, setStatus] = useState<Status>();
  const [plan, setPlan] = useState<Plan>();
  const [testCase, setTestCase] = useState("");
  const [confirmed, setConfirmed] = useState(false);
  const [results, setResults] = useState<Record<Side, string>>();
  const [pages, setPages] = useState<{ snapshot: string; lengths: Record<Side, number> }>();
  const [pagesReady, setPagesReady] = useState(false);
  const [ratings, setRatings] = useState<Pair>({ baseline: 0, candidate: 0 });
  const [reviewed, setReviewed] = useState(false);
  const [retiring, setRetiring] = useState(false);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");
  const request = <T,>(action: string, fields: Record<string, unknown> = {}) =>
    invoke<T>("backend_workforce_trial", { id: proposalId, body: { action: `corroboration_${action}`, ...fields } });
  async function run(action: () => Promise<void>) {
    if (busy) return;
    setBusy(true); setNotice("");
    try { await action(); }
    catch {
      setPlan(undefined); setResults(undefined); setPages(undefined); setPagesReady(false); setConfirmed(false); setReviewed(false); setRetiring(false);
      setNotice("The corroboration or its evidence changed. Refresh and review again.");
    } finally { setBusy(false); }
  }
  async function refresh() {
    setStatus(await request<Status>("status")); setPlan(undefined); setResults(undefined); setPages(undefined); setPagesReady(false);
    setConfirmed(false); setReviewed(false); setRetiring(false);
  }
  async function preview() {
    const p = await request<Plan>("preview", { test_case: testCase });
    if (p.proposal_id !== proposalId || !digest(p.review_sha256) || !digest(p.primary_review_sha256)
        || p.request_limit !== 2 || p.token_limit !== 32768 || p.output_limit !== 512) throw new Error();
    setPlan(p); setConfirmed(false);
  }
  async function start() {
    if (!plan || !confirmed) return;
    await request("start", { test_case: plan.test_case, review_sha256: plan.review_sha256, confirmed: true });
    await refresh(); setNotice("Two additional tool-free requests were queued. No instruction was applied.");
  }
  async function inspect() {
    const r = await request<Status & { results: Record<Side, string> | null; result_lengths: Record<Side, number> }>("review");
    if (!digest(r.snapshot_sha256) || !(r.results ? sides.every(s => typeof r.results?.[s] === "string") :
      sides.every(s => Number.isSafeInteger(r.result_lengths?.[s]) && r.result_lengths[s] >= 0 && r.result_lengths[s] <= 64000))) throw new Error();
    setStatus(r); setResults(r.results ?? undefined); setPages(r.results ? undefined : { snapshot: r.snapshot_sha256!, lengths: r.result_lengths });
    setPagesReady(false); setRatings({ baseline: 0, candidate: 0 }); setReviewed(false); setRetiring(false);
  }
  async function rate() {
    if (!status?.snapshot_sha256 || !reviewed || pages && !pagesReady || !sides.every(s => ratings[s] >= 1 && ratings[s] <= 5)) return;
    setStatus(await request<Status>("rate", { snapshot_sha256: status.snapshot_sha256, ratings, confirmed: true }));
    setResults(undefined); setPages(undefined); setPagesReady(false); setReviewed(false);
    setNotice("Ratings recorded. Proposal approval and application remain separate.");
  }
  async function retire() {
    if (!retiring || !status?.snapshot_sha256) return;
    setStatus(await request<Status>("retire", { snapshot_sha256: status.snapshot_sha256, confirmed: true }));
    setRetiring(false); setResults(undefined); setPages(undefined);
    setNotice("Corroboration retired. Its usage remains recorded; no new work was started.");
  }
  async function previewRetirement() {
    const r = await request<Status>("retire_preview");
    if (!digest(r.snapshot_sha256) || !["settled", "rated"].includes(r.state)) throw new Error();
    setStatus(r); setRetiring(true); setResults(undefined); setPages(undefined);
  }
  return <section className="candidate" aria-label="Independent trial corroboration">
    <h5>Optional second test case</h5>
    <p>Review a distinct non-sensitive case against the same source and proposal. This uses two additional Strict Free requests, with tools and delegation disabled. Ratings are your judgement.</p>
    <button type="button" disabled={busy} onClick={() => void run(refresh)}>Check corroboration status</button>
    {status?.state === "none" && !plan && <div>
      <label>Distinct test case <textarea maxLength={1500} value={testCase} disabled={busy} onChange={e => setTestCase(e.target.value)} /></label>
      <button type="button" disabled={busy || testCase.trim().length < 8} onClick={() => void run(preview)}>Preview second case</button>
    </div>}
    {plan && <div>
      <p>{plan.provider} · {plan.model} · {plan.request_limit} requests · {plan.output_limit} output tokens each · {plan.token_limit} shared estimated tokens</p>
      <h6>Source instruction</h6><pre>{plan.baseline}</pre><h6>Proposed instruction</h6><pre>{plan.candidate}</pre>
      <h6>Second case</h6><pre>{plan.test_case}</pre>
      <label><input type="checkbox" checked={confirmed} disabled={busy} onChange={e => setConfirmed(e.target.checked)} />
        I approve these two additional tool-free requests.</label>
      <button type="button" disabled={busy || !confirmed} onClick={() => void run(start)}>Run second case</button>
      <button type="button" disabled={busy} onClick={() => { setPlan(undefined); setConfirmed(false); }}>Cancel review</button>
    </div>}
    {status && status.state !== "none" && <div>
      <p>Corroboration {status.state}</p>
      {status.summary && sides.map(s => <p key={s}>{s} · {status.summary?.sides[s].state} · {status.summary?.sides[s].reported_tokens ?? "unknown"} reported tokens · {status.summary?.sides[s].duration_seconds?.toFixed(2) ?? "unknown"} s</p>)}
      {(status.state === "settled" || status.state === "rated") && <>
        <button type="button" disabled={busy} onClick={() => void run(inspect)}>Review second-case results</button>
        {status.can_retire && <button type="button" disabled={busy} onClick={() => void run(previewRetirement)}>Review retirement</button>}
      </>}
      {status.ratings && <p>Quality · source {status.ratings.baseline}/5 · proposed {status.ratings.candidate}/5</p>}
    </div>}
    {(results || pages) && <div>
      {pages && <WorkforceTrialResultPages key={pages.snapshot} proposalId={proposalId} snapshot={pages.snapshot}
        lengths={pages.lengths} corroboration onReady={() => setPagesReady(true)} />}
      {sides.map(s => <div key={s}><h6>{s} result</h6>{results && <pre>{results[s]}</pre>}
        {status?.state !== "rated" && <label>Quality for {s} <select disabled={busy} value={ratings[s]} onChange={e => setRatings(old => ({ ...old, [s]: Number(e.target.value) }))}>
          <option value={0}>Select rating</option>{[1, 2, 3, 4, 5].map(n => <option key={n} value={n}>{n}</option>)}
        </select></label>}</div>)}
      {status?.state !== "rated" && <>
        <label><input type="checkbox" checked={reviewed} disabled={busy} onChange={e => setReviewed(e.target.checked)} /> I reviewed both exact results.</label>
        <button type="button" disabled={busy || !reviewed || !!pages && !pagesReady || sides.some(s => !ratings[s])} onClick={() => void run(rate)}>Record second-case ratings</button>
      </>}
      {status?.state === "rated" && status.ratings && <CorroborationRatingCorrection
        key={JSON.stringify(status.ratings)} proposalId={proposalId} current={status.ratings} onRecorded={async () => {
          onChanged(); await refresh(); setNotice("Rating correction recorded. Review proposal approval again.");
        }} />}
    </div>}
    {retiring && <div><p>Retire this case without using its ratings. Results and usage remain recorded. No further case can be started.</p>
      <button type="button" disabled={busy} onClick={() => void run(retire)}>Confirm retirement</button>
      <button type="button" disabled={busy} onClick={() => setRetiring(false)}>Cancel retirement</button></div>}
    <p role="status">{notice}</p>
  </section>;
}
