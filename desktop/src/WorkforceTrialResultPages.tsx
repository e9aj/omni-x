import { useRef, useState } from "react";
import { invoke } from "@tauri-apps/api/core";
import { checkedTrialResultPage, TRIAL_RESULT_PAGE_SIZE as PAGE, type TrialResultPage } from "./workforce-trial-result-pages";

type Side = "baseline" | "candidate";
type Page = TrialResultPage;

function ResultPage({ proposalId, snapshot, side, length, corroboration, onReady }: {
  proposalId: string; snapshot: string; side: Side; length: number; corroboration: boolean; onReady: () => void;
}) {
  const [page, setPage] = useState<Page>();
  const [through, setThrough] = useState(0);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(false);
  async function load(offset: number) {
    if (busy || offset > through) return;
    setBusy(true); setError(false);
    try {
      const response = await invoke<Page>("backend_workforce_trial", { id: proposalId, body: {
        action: corroboration ? "corroboration_result_page" : "result_page", snapshot_sha256: snapshot, side, offset,
      } });
      const p = checkedTrialResultPage(response, snapshot, side, offset, length);
      const end = offset + Array.from(p.text).length;
      setPage(p);
      const next = offset <= through ? Math.max(through, end) : through;
      setThrough(next);
      if (next === length) onReady();
    } catch { setError(true); }
    finally { setBusy(false); }
  }
  return <section aria-label={`${side} result pages`}>
    <h6>{side} result · {length} characters</h6>
    {length === 0 ? <p>Empty result.</p> : !page ? <button type="button" disabled={busy} onClick={() => void load(0)}>Load {side} result</button> : <>
      <p>Presented {through} of {length} characters.</p><pre>{page.text}</pre>
      <button type="button" disabled={busy || page.offset === 0} onClick={() => void load(Math.max(0, page.offset - PAGE))}>Previous page</button>
      <button type="button" disabled={busy || page.next_offset === null} onClick={() => { if (page.next_offset !== null) void load(page.next_offset); }}>Next page</button>
    </>}
    {error && <p role="alert">The saved result changed or could not be verified. Refresh the trial and review again.</p>}
  </section>;
}

export function WorkforceTrialResultPages({ proposalId, snapshot, lengths, corroboration = false, onReady }: {
  proposalId: string; snapshot: string; lengths: Record<Side, number>; corroboration?: boolean; onReady: () => void;
}) {
  const ready = useRef(new Set<Side>((["baseline", "candidate"] as Side[]).filter(side => lengths[side] === 0)));
  if (!/^[a-f0-9]{64}$/.test(snapshot) || ![lengths.baseline, lengths.candidate].every(n => Number.isSafeInteger(n) && n >= 0 && n <= 64000)) {
    return <p role="alert">The result lengths could not be verified. Refresh the trial.</p>;
  }
  return <>{(["baseline", "candidate"] as Side[]).map(side => <ResultPage key={side} proposalId={proposalId}
    snapshot={snapshot} side={side} length={lengths[side]} corroboration={corroboration} onReady={() => {
      ready.current.add(side); if (ready.current.size === 2) onReady();
    }} />)}</>;
}
