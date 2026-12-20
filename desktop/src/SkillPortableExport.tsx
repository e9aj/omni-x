import { useEffect, useRef, useState } from "react";
import { invoke } from "@tauri-apps/api/core";
import { confirmPortableSkill, portableSkillSnapshot, type PortableSkill } from "./portable-skill";

export default function SkillPortableExport({ name, connected }: { name: string; connected: boolean }) {
  const [review, setReview] = useState<PortableSkill>();
  const [acknowledged, setAcknowledged] = useState(false);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");
  const generation = useRef(0);
  useEffect(() => {
    ++generation.current;
    setReview(undefined); setAcknowledged(false); setBusy(false); setNotice("");
    return () => { ++generation.current; };
  }, [name, connected]);

  async function current() {
    return portableSkillSnapshot(await invoke<unknown>("backend_skill_inspect", { name }), name);
  }
  async function prepare() {
    if (!connected || busy) return;
    const ticket = ++generation.current;
    setBusy(true); setReview(undefined); setAcknowledged(false); setNotice("");
    try {
      const snapshot = await current();
      if (ticket === generation.current) setReview(snapshot);
    } catch (error) {
      if (ticket === generation.current) setNotice(error instanceof Error ? error.message : "The skill could not be reviewed.");
    } finally { if (ticket === generation.current) setBusy(false); }
  }
  async function exportFile() {
    if (!review || !acknowledged || !connected || busy) return;
    const ticket = ++generation.current;
    setBusy(true); setNotice("");
    try {
      const snapshot = await current();
      if (ticket !== generation.current) return;
      confirmPortableSkill(review, snapshot);
    } catch {
      if (ticket === generation.current) {
        setReview(undefined); setAcknowledged(false);
        setNotice("The exact skill could not be verified for export. Prepare a new review.");
        setBusy(false);
      }
      return;
    }
    if (ticket !== generation.current) return;
    try {
      const saved = await invoke<boolean>("save_reviewed_skill_markdown", { name, text: review.content });
      if (ticket !== generation.current) return;
      setAcknowledged(false);
      setNotice(saved ? "Reviewed SKILL.md saved as a new file. Local import creates a disabled draft."
        : "Save cancelled. No file was created.");
    } catch {
      if (ticket === generation.current) {
        setAcknowledged(false);
        setNotice("The reviewed file could not be saved. Check the destination and confirm again to retry.");
      }
    } finally { if (ticket === generation.current) setBusy(false); }
  }
  return <section aria-label={`Portable export for ${name}`}>
    <button type="button" disabled={!connected || busy} onClick={() => void prepare()}>Review portable SKILL.md</button>
    {review && <div className="candidate">
      <h4>Exact portable instruction file</h4>
      <p className="muted">Only a single instruction file is included. Check for private information before downloading. Import creates a separate disabled draft after approval.</p>
      <small>Manifest SHA-256 {review.manifestSha256} · file SHA-256 {review.fileSha256}</small>
      <pre className="skill-file-preview">{review.content}</pre>
      <label className="checkbox-row"><input type="checkbox" checked={acknowledged} disabled={busy} onChange={(event) => setAcknowledged(event.target.checked)} /> I reviewed this exact file for private information</label>
      <button type="button" disabled={!connected || busy || !acknowledged} onClick={() => void exportFile()}>Save reviewed SKILL.md</button>
      <button type="button" disabled={busy} onClick={() => { setReview(undefined); setAcknowledged(false); setNotice(""); }}>Discard export review</button>
    </div>}
    {notice && <p role="status">{notice}</p>}
  </section>;
}
