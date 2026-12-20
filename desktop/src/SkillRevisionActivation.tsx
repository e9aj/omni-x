import { useEffect, useRef, useState } from "react";
import { invoke } from "@tauri-apps/api/core";

type Review = { revision_name: string; revision_sha256: string; source_name: string; source_sha256: string;
  lineage_event_id: number; review_sha256: string };
type Preview = { review: Review; contents: Record<string, string>; policy_changed: false };

export function SkillRevisionActivation({ name, connected, onChanged }: {
  name: string; connected: boolean; onChanged: () => void;
}) {
  const [preview, setPreview] = useState<Preview>();
  const [confirmed, setConfirmed] = useState(false);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");
  const generation = useRef(0);
  useEffect(() => {
    ++generation.current; setPreview(undefined); setConfirmed(false); setBusy(false); setNotice("");
    return () => { ++generation.current; };
  }, [name, connected]);
  const hash = (value: unknown) => typeof value === "string" && /^[a-f0-9]{64}$/.test(value);
  async function inspect() {
    if (!connected || busy) return;
    const ticket = ++generation.current;
    setBusy(true); setPreview(undefined); setConfirmed(false); setNotice("");
    try {
      const result = await invoke<Preview>("backend_skill_revision_activation", { name });
      const r = result?.review;
      if (!r || r.revision_name !== name || typeof r.source_name !== "string" || r.source_name === name ||
          r.source_name.length > 64 || !/^[a-z0-9]+(?:-[a-z0-9]+)*$/.test(r.source_name) ||
          !hash(r.revision_sha256) || !hash(r.source_sha256) || !hash(r.review_sha256) ||
          !Number.isSafeInteger(r.lineage_event_id) || r.lineage_event_id < 1 || result.policy_changed !== false ||
          typeof result.contents?.[name] !== "string" || result.contents[name].length > 20000 ||
          typeof result.contents?.[r.source_name] !== "string" || result.contents[r.source_name].length > 20000) throw new Error();
      if (ticket === generation.current) setPreview(result);
    } catch {
      if (ticket === generation.current) setNotice("The enabled parent and disabled revision could not be verified for switching.");
    } finally { if (ticket === generation.current) setBusy(false); }
  }
  async function activate() {
    if (!connected || busy || !preview || !confirmed) return;
    const ticket = ++generation.current;
    setBusy(true); setNotice("");
    try {
      const result = await invoke<{ activated: boolean; history_recorded: boolean; review: Review }>(
        "backend_skill_revision_activation", { name, reviewSha256: preview.review.review_sha256, confirmed: true });
      if (result?.activated !== true || result.review?.review_sha256 !== preview.review.review_sha256 ||
          typeof result.history_recorded !== "boolean") throw new Error();
      if (ticket !== generation.current) return;
      setNotice(result.history_recorded ? "The parent was disabled and the revision enabled." :
        "The switch succeeded, but history could not be recorded. Review the skill states.");
      setPreview(undefined); setConfirmed(false); onChanged();
    } catch {
      if (ticket === generation.current) {
        setPreview(undefined); setConfirmed(false);
        setNotice("The switch could not be confirmed. Refresh skill states before retrying."); onChanged();
      }
    } finally { if (ticket === generation.current) setBusy(false); }
  }
  return <section aria-label={`Switch to skill revision ${name}`}>
    <button type="button" disabled={!connected || busy} onClick={() => void inspect()}>Review switch to {name}</button>
    {preview && <section className="candidate">
      <h5>Review exact skill switch</h5>
      <p>Disable {preview.review.source_name} and enable {name}. Both versions remain on disk. No permissions or credentials are granted.</p>
      <p>Parent manifest {preview.review.source_sha256}</p><pre className="skill-file-preview">{preview.contents[preview.review.source_name]}</pre>
      <p>Revision manifest {preview.review.revision_sha256}</p><pre className="skill-file-preview">{preview.contents[name]}</pre>
      <label><input type="checkbox" checked={confirmed} disabled={busy} onChange={event => setConfirmed(event.target.checked)} />
        I reviewed both exact versions and approve this switch.</label>
      <button type="button" disabled={!connected || busy || !confirmed} onClick={() => void activate()}>Request switch approval</button>
      <button type="button" disabled={busy} onClick={() => { setPreview(undefined); setConfirmed(false); }}>Cancel review</button>
    </section>}
    {notice && <p role="status">{notice}</p>}
  </section>;
}
