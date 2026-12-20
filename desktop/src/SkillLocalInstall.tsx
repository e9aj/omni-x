import { useEffect, useRef, useState } from "react";
import { invoke } from "@tauri-apps/api/core";
import type { LocalSkillFileReview } from "./skill-file-review";
import { prepareLocalSkillInstall, requireDisabledSkillReadback, reviewedLocalSkillInstall,
  type InstalledSkill, type LocalSkillInstall } from "./skill-local-install";

export default function SkillLocalInstall({ source, occupied, connected, onInstalled }: {
  source?: LocalSkillFileReview; occupied: string[]; connected: boolean; onInstalled: (skill: InstalledSkill) => void;
}) {
  const [review, setReview] = useState<LocalSkillInstall>();
  const [attempt, setAttempt] = useState<LocalSkillInstall>();
  const [confirmed, setConfirmed] = useState(false);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");
  const live = useRef({ source, occupied, connected });
  live.current = { source, occupied, connected };
  const mounted = useRef(true);
  useEffect(() => { mounted.current = true; return () => { mounted.current = false; }; }, []);
  useEffect(() => { setReview(undefined); setConfirmed(false); }, [source]);

  async function readback(expected: LocalSkillInstall) {
    const [inspected, catalogue] = await Promise.all([
      invoke<unknown>("backend_skill_inspect", { name: expected.name }), invoke<unknown>("backend_skills"),
    ]);
    return requireDisabledSkillReadback(expected, inspected, catalogue);
  }
  function preview() {
    if (!source || !connected || busy || attempt) return;
    try { setReview(prepareLocalSkillInstall(source, occupied)); setConfirmed(false); setNotice(""); }
    catch (error) { setReview(undefined); setNotice(String(error)); }
  }
  async function install() {
    if (!source || !review || !confirmed || !connected || busy || attempt) return;
    setBusy(true); setNotice("");
    let requested = false;
    try {
      const catalogue = await invoke<{ skills: InstalledSkill[] }>("backend_skills");
      if (!mounted.current || !live.current.connected || !live.current.source || live.current.source !== source ||
          !Array.isArray(catalogue?.skills)) throw new Error("The current catalogue is unavailable.");
      const body = reviewedLocalSkillInstall(review, live.current.source, catalogue.skills.map(item => item.name));
      setAttempt(review); requested = true;
      await invoke("backend_skill_draft", { ...body, sourceWorkforce: null, sourceWorkflow: null });
      const skill = await readback(review);
      onInstalled(skill);
      if (mounted.current) { setAttempt(undefined); setReview(undefined); setConfirmed(false); setNotice("Exact local skill confirmed as disabled. Enablement requires a separate review."); }
    } catch {
      if (mounted.current) {
        setReview(undefined); setConfirmed(false);
        setNotice(requested ? "Creation could not be confirmed. Check the saved state before any further attempt." : "The file or catalogue changed or could not be checked. Preview again.");
      }
    } finally { if (mounted.current) setBusy(false); }
  }
  async function check() {
    if (!attempt || !connected || busy) return;
    setBusy(true); setNotice("");
    try {
      const skill = await readback(attempt); onInstalled(skill);
      if (mounted.current) { setAttempt(undefined); setNotice("A matching disabled skill exists. Its creation origin remains unconfirmed."); }
    } catch { if (mounted.current) setNotice("No matching disabled skill could be confirmed. Inspect pending approvals and the catalogue before dismissing this uncertainty."); }
    finally { if (mounted.current) setBusy(false); }
  }
  if (!source && !attempt && !notice) return null;
  return <section className="candidate" aria-label="Install reviewed local skill as disabled draft">
    {source && <><p>Install the reviewed instruction file as a new disabled local skill. No permissions, credentials or enablement are granted.</p>
      <button type="button" disabled={!connected || busy || !!attempt} onClick={preview}>Preview disabled installation</button></>}
    {review && source?.exactSource === review.source.exactSource && <>
      <p>Exact file to be created in the local workspace as {review.name}/SKILL.md. Line endings and front matter are normalised.</p>
      <pre className="skill-file-preview">{review.content}</pre>
      <label className="checkbox-row"><input type="checkbox" checked={confirmed} disabled={busy} onChange={event => setConfirmed(event.target.checked)} /> I reviewed this exact file and intend to request disabled installation.</label>
      <button type="button" disabled={!connected || busy || !confirmed} onClick={() => void install()}>Request disabled installation</button>
      <button type="button" disabled={busy} onClick={() => { setReview(undefined); setConfirmed(false); }}>Discard installation preview</button>
    </>}
    {attempt && <div role="status"><p>Installation outcome for {attempt.name} is pending or unconfirmed.</p>
      <button type="button" disabled={!connected || busy} onClick={() => void check()}>Check exact disabled skill</button>
      <button type="button" disabled={busy} onClick={() => {
        if (window.confirm("Have you checked pending approvals and the local catalogue? Dismissing this notice does not cancel an outstanding request.")) {
          setAttempt(undefined); setNotice("Uncertainty dismissed by owner. No retry was made.");
        }
      }}>Dismiss after checking pending approvals</button></div>}
    {notice && <p role="status">{notice}</p>}
  </section>;
}
