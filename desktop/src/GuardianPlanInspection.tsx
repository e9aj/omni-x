import { useEffect, useRef, useState } from "react";
import { invoke } from "@tauri-apps/api/core";
import { requirePlanInspection, type PlanInspection } from "./guardian-plan-inspection";

export default function GuardianPlanInspection({ assessmentId, findingId, updated, eventId, created, due, disabled }: {
  assessmentId: string; findingId: string; updated: number; eventId: number; created: number;
  due: string | null | undefined; disabled: boolean;
}) {
  const [value, setValue] = useState<PlanInspection>();
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");
  const generation = useRef(0);
  useEffect(() => {
    ++generation.current; setValue(undefined); setBusy(false); setNotice("");
    return () => { ++generation.current; };
  }, [assessmentId, findingId, updated, eventId, created, due, disabled]);
  async function inspect() {
    if (disabled || busy) return;
    const ticket = ++generation.current;
    setBusy(true); setValue(undefined); setNotice("");
    try {
      const raw: unknown = await invoke("backend_security_workspace", { action: "finding_plan_inspection",
        assessmentId, findingId, payload: { expected_updated: updated, event_id: eventId } });
      const result = requirePlanInspection(raw, { assessmentId, findingId, updated, eventId, created, due });
      if (ticket === generation.current) setValue(result);
    } catch {
      if (ticket === generation.current) setNotice("The saved plan could not be safely loaded. Refresh the finding history.");
    } finally { if (ticket === generation.current) setBusy(false); }
  }
  return <section aria-label="Saved remediation plan revision">
    <button type="button" disabled={disabled || busy} onClick={() => void inspect()}>Inspect saved plan revision</button>
    {value && <div className="candidate">
      <p>{value.approval_event_id ? "Approval recorded before the next plan revision." : "No approval recorded before the next plan revision."}</p>
      <dl><dt>Owner</dt><dd>{value.owner}</dd><dt>Due date</dt><dd>{value.due_date ?? "Not scheduled"}</dd>
        <dt>Plan</dt><dd className="preserve-lines">{value.plan}</dd>
        <dt>Owner verification note</dt><dd className="preserve-lines">{value.verification_note || "None recorded"}</dd>
        <dt>Due-date change reason</dt><dd className="preserve-lines">{value.due_change_reason || "None recorded"}</dd></dl>
      <p className="muted">Historical owner records, unverified. Inspection changes no plan or finding.</p>
      <button type="button" onClick={() => setValue(undefined)}>Hide plan revision</button>
    </div>}
    {notice && <p role="status">{notice}</p>}
  </section>;
}
