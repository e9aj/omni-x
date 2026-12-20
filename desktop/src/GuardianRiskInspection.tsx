import { useEffect, useRef, useState } from "react";
import { invoke } from "@tauri-apps/api/core";
import { requireRiskInspection, type RiskInspection } from "./guardian-risk-inspection";

export default function GuardianRiskInspection({ assessmentId, findingId, updated, eventId, kind, created, due, disabled }: {
  assessmentId: string; findingId: string; updated: number; eventId: number; kind: string; created: number;
  due: string | null | undefined; disabled: boolean;
}) {
  const [value, setValue] = useState<RiskInspection>();
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");
  const generation = useRef(0);
  useEffect(() => {
    ++generation.current; setValue(undefined); setBusy(false); setNotice("");
    return () => { ++generation.current; };
  }, [assessmentId, findingId, updated, eventId, kind, created, due, disabled]);
  async function inspect() {
    if (disabled || busy) return;
    const ticket = ++generation.current;
    setBusy(true); setValue(undefined); setNotice("");
    try {
      const raw: unknown = await invoke("backend_security_workspace", { action: "finding_risk_inspection",
        assessmentId, findingId, payload: { expected_updated: updated, event_id: eventId } });
      const result = requireRiskInspection(raw, { assessmentId, findingId, updated, eventId, kind, created, due });
      if (ticket === generation.current) setValue(result);
    } catch {
      if (ticket === generation.current) setNotice("The saved decision could not be safely loaded. Refresh the finding history.");
    } finally { if (ticket === generation.current) setBusy(false); }
  }
  return <section aria-label="Saved owner risk decision">
    <button type="button" disabled={disabled || busy} onClick={() => void inspect()}>Inspect saved risk decision</button>
    {value && <div className="candidate"><p>Owner-attested decision · review by {value.review_due_date}</p>
      <p>Rationale: {value.rationale}</p><p className="muted">Historical owner statement, unverified. This view changes no risk decision.</p>
      <button type="button" onClick={() => setValue(undefined)}>Hide decision</button></div>}
    {notice && <p role="status">{notice}</p>}
  </section>;
}
