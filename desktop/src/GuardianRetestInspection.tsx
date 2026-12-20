import { useEffect, useRef, useState } from "react";
import { invoke } from "@tauri-apps/api/core";
import { requireRetestInspection, type RetestInspection } from "./guardian-retest-inspection";

export default function GuardianRetestInspection({ assessmentId, findingId, updated, eventId, outcome, disabled }: {
  assessmentId: string; findingId: string; updated: number; eventId: number; outcome: string; disabled: boolean;
}) {
  const [value, setValue] = useState<RetestInspection>();
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");
  const generation = useRef(0);
  useEffect(() => {
    ++generation.current; setValue(undefined); setBusy(false); setNotice("");
    return () => { ++generation.current; };
  }, [assessmentId, findingId, updated, eventId, outcome, disabled]);
  async function inspect() {
    if (disabled || busy) return;
    const ticket = ++generation.current;
    setBusy(true); setValue(undefined); setNotice("");
    try {
      const raw = await invoke<unknown>("backend_security_workspace", {
        action: "finding_retest_inspection", assessmentId, findingId,
        payload: { expected_updated: updated, event_id: eventId },
      });
      const result = requireRetestInspection(raw, { assessmentId, findingId, updated, eventId, outcome });
      if (ticket === generation.current) setValue(result);
    } catch {
      if (ticket === generation.current) setNotice("The saved observation could not be safely loaded. Refresh the finding history.");
    } finally { if (ticket === generation.current) setBusy(false); }
  }
  return <section aria-label="Saved owner retest observation">
    <button type="button" disabled={disabled || busy} onClick={() => void inspect()}>Inspect saved observation</button>
    {value && <div className="candidate">
      <p>Owner-attested {value.outcome} · recorded {new Date(value.created * 1000).toLocaleString()} · plan revision {value.expected_plan_updated}</p>
      <p className="muted">Saved owner statement, unverified. This view makes no changes to the finding.</p>
      <p>Method: {value.method}</p><p>Reference: {value.reference}</p><p>Observation: {value.observation}</p>
      <button type="button" onClick={() => setValue(undefined)}>Hide observation</button>
    </div>}
    {notice && <p role="status">{notice}</p>}
  </section>;
}
