import { useState } from "react";
import { invoke } from "@tauri-apps/api/core";
import type { SecurityAssessment } from "./security-types";

type Scope = { title: string; targets: string[]; methods: string[] };
type Review = Scope & { source_id: string; source_updated: number; engagement: SecurityAssessment["engagement"]; state: "draft"; authorization_expires: null };

export function GuardianDraftScopeCopy({ source, disabled, onCreated }: {
  source: SecurityAssessment; disabled: boolean; onCreated: (id: string) => Promise<unknown>;
}) {
  const [scope, setScope] = useState<Scope>({ title: "", targets: [], methods: [] });
  const [review, setReview] = useState<{ data: Review; digest: string } | null>(null);
  const [acknowledged, setAcknowledged] = useState(false);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");
  const request = { expected_updated: source.updated, title: scope.title.trim(), targets: scope.targets, methods: scope.methods };
  const current = !!review && review.data.source_id === source.id && review.data.source_updated === source.updated &&
    review.data.title === request.title && JSON.stringify(review.data.targets) === JSON.stringify(request.targets) &&
    JSON.stringify(review.data.methods) === JSON.stringify(request.methods) && review.data.engagement === source.engagement &&
    review.data.state === "draft" && review.data.authorization_expires === null;
  function change(next: Scope) { setScope(next); setReview(null); setAcknowledged(false); setNotice(""); }
  function toggle(key: "targets" | "methods", value: string) {
    change({ ...scope, [key]: scope[key].includes(value) ? scope[key].filter((item) => item !== value) : [...scope[key], value] });
  }
  async function preview() {
    if (disabled || busy || !request.title || !scope.targets.length || !scope.methods.length) return;
    setBusy(true); setNotice(""); setReview(null); setAcknowledged(false);
    try {
      const result = await invoke<{ review: Review; review_sha256: string }>("backend_security_workspace", {
        action: "draft_scope_copy", assessmentId: source.id, findingId: null, payload: { action: "preview", ...request },
      });
      if (!result?.review || !/^[a-f0-9]{64}$/.test(result.review_sha256) || result.review.source_id !== source.id ||
          result.review.source_updated !== source.updated || result.review.title !== request.title ||
          result.review.engagement !== source.engagement || result.review.state !== "draft" || result.review.authorization_expires !== null ||
          JSON.stringify(result.review.targets) !== JSON.stringify(scope.targets) || JSON.stringify(result.review.methods) !== JSON.stringify(scope.methods)) throw new Error();
      setReview({ data: result.review, digest: result.review_sha256 });
    } catch { setNotice("Preview could not be confirmed. Refresh the assessment and review again."); }
    finally { setBusy(false); }
  }
  async function create() {
    if (disabled || busy || !current || !review || !acknowledged) return;
    setBusy(true); setNotice("");
    try {
      const result = await invoke<{ id: string; state: string; review_sha256: string }>("backend_security_workspace", {
        action: "draft_scope_copy", assessmentId: source.id, findingId: null,
        payload: { action: "create", ...request, review_sha256: review.digest, owner_acknowledged: true },
      });
      if (!result?.id || result.state !== "draft" || result.review_sha256 !== review.digest) throw new Error();
      change({ title: "", targets: [], methods: [] });
      setNotice("New draft created. Authorise it separately before any assessment work.");
      await onCreated(result.id);
    } catch {
      setReview(null); setAcknowledged(false);
      setNotice("Creation could not be confirmed. Refresh assessments before retrying.");
    } finally { setBusy(false); }
  }
  return <details className="candidate">
    <summary>Create a draft from this saved scope</summary>
    <p className="muted">Choose an exact subset of this assessment’s targets and methods. The new draft receives no authorisation, findings or decisions. No scanner runs and no target is contacted.</p>
    <fieldset disabled={disabled || busy}><legend>New draft scope</legend>
      <label>New draft title<input maxLength={120} value={scope.title} onChange={(event) => change({ ...scope, title: event.target.value })} /></label>
      <fieldset><legend>Targets to include</legend>{source.targets.map((target) => <label key={target}><input type="checkbox" checked={scope.targets.includes(target)} onChange={() => toggle("targets", target)} /> {target}</label>)}</fieldset>
      <fieldset><legend>Methods to include</legend>{source.methods.map((method) => <label key={method}><input type="checkbox" checked={scope.methods.includes(method)} onChange={() => toggle("methods", method)} /> {method}</label>)}</fieldset>
      <button type="button" disabled={!request.title || !scope.targets.length || !scope.methods.length} onClick={() => void preview()}>Preview draft scope</button>
      {review && !current && <p role="alert">The source changed. Preview the scope again.</p>}
      {review && current && <section aria-label="Exact new draft scope">
        <h4>Review new draft</h4><p>{review.data.title} · {review.data.engagement} · draft</p>
        <p>Targets: {review.data.targets.join(", ")}</p><p>Methods: {review.data.methods.join(", ")}</p>
        <p>Scope review SHA-256: <code>{review.digest}</code></p>
        <label><input type="checkbox" checked={acknowledged} onChange={(event) => setAcknowledged(event.target.checked)} /> I reviewed this exact scope for the new draft.</label>
        <button type="button" disabled={!acknowledged} onClick={() => void create()}>Create reviewed draft</button>
        <button type="button" onClick={() => { setReview(null); setAcknowledged(false); }}>Discard preview</button>
      </section>}
    </fieldset>
    {notice && <p role="status">{notice}</p>}
  </details>;
}
