import { useState } from "react";
import { invoke } from "@tauri-apps/api/core";

type Review = { revision_name: string; revision_sha256: string; source_name: string; source_sha256: string;
  source_enabled: boolean; lineage_event_id: number; review_sha256: string };
type Preview = { review: Review; contents: Record<string, string>; policy_changed: false };

export function SkillRevisionRollback({ name, connected, onChanged }: {
  name: string; connected: boolean; onChanged: () => void;
}) {
  const [preview, setPreview] = useState<Preview>();
  const [confirmed, setConfirmed] = useState(false);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");
  const hash = (v: unknown) => typeof v === "string" && /^[a-f0-9]{64}$/.test(v);
  const validName = (v: unknown): v is string => typeof v === "string" && v.length <= 64 &&
    /^[a-z0-9]+(?:-[a-z0-9]+)*$/.test(v);
  async function inspect() {
    if (!connected || busy) return;
    setBusy(true); setPreview(undefined); setConfirmed(false); setNotice("");
    try {
      const p = await invoke<Preview>("backend_skill_revision_rollback", { name });
      const r = p?.review;
      if (!r || r.revision_name !== name || !validName(r.source_name) || r.source_name === name ||
          !hash(r.revision_sha256) || !hash(r.source_sha256) || !hash(r.review_sha256) ||
          typeof r.source_enabled !== "boolean" || !Number.isSafeInteger(r.lineage_event_id) || r.lineage_event_id < 1 ||
          p.policy_changed !== false || typeof p.contents?.[name] !== "string" ||
          typeof p.contents?.[r.source_name] !== "string" || p.contents[name].length > 20000 ||
          p.contents[r.source_name].length > 20000) throw new Error();
      setPreview(p);
    } catch { setNotice("The direct parent or its prior enable review could not be verified."); }
    finally { setBusy(false); }
  }
  async function rollback() {
    if (!connected || busy || !preview || !confirmed) return;
    setBusy(true); setNotice("");
    try {
      const result = await invoke<{ rolled_back: boolean; history_recorded: boolean; review: Review }>(
        "backend_skill_revision_rollback", { name, reviewSha256: preview.review.review_sha256, confirmed: true });
      if (!result?.rolled_back || result.review?.review_sha256 !== preview.review.review_sha256 ||
          typeof result.history_recorded !== "boolean") throw new Error();
      setNotice(result.history_recorded ? "The revision was disabled and its retained parent enabled." :
        "The switch succeeded, but its history could not be recorded. Review the skill states.");
      setPreview(undefined); setConfirmed(false); onChanged();
    } catch {
      setPreview(undefined); setConfirmed(false);
      setNotice("The switch could not be confirmed. Refresh skill states before retrying.");
      onChanged();
    } finally { setBusy(false); }
  }
  return <section aria-label={`Rollback skill revision ${name}`}>
    <button type="button" disabled={!connected || busy} onClick={() => void inspect()}>Review rollback for {name}</button>
    {preview && <section className="candidate">
      <h5>Review exact skill switch</h5>
      <p>Disable {name} and enable its retained parent {preview.review.source_name}. The parent
        {preview.review.source_enabled ? " is already enabled." : " was previously reviewed for enablement."}</p>
      <p>Revision manifest {preview.review.revision_sha256}</p><pre className="skill-file-preview">{preview.contents[name]}</pre>
      <p>Parent manifest {preview.review.source_sha256}</p><pre className="skill-file-preview">{preview.contents[preview.review.source_name]}</pre>
      <label><input type="checkbox" checked={confirmed} onChange={e => setConfirmed(e.target.checked)} />
        I reviewed both exact versions and approve this switch.</label>
      <button type="button" disabled={!connected || busy || !confirmed} onClick={() => void rollback()}>Request rollback approval</button>
      <button type="button" disabled={busy} onClick={() => { setPreview(undefined); setConfirmed(false); }}>Cancel review</button>
    </section>}
    {notice && <p role="status">{notice}</p>}
  </section>;
}
