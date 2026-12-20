import { useEffect, useRef, useState } from "react";
import { invoke } from "@tauri-apps/api/core";
import { requireSkillSelectionReview, type SkillSelectionBlocker, type SkillSelectionReview } from "./skill-selection-review";

const REASONS: Record<SkillSelectionBlocker, string> = {
  disabled: "The skill is disabled.",
  review_required: "The current package has no matching approval.",
  unverified_dependencies: "Declared external dependencies cannot be verified.",
  external_references: "The package links to a separate skill.",
  no_name_match: "The example prompt does not match the skill name.",
};

export default function SkillSelectionReviewView({ name, connected }: { name: string; connected: boolean }) {
  const [prompt, setPrompt] = useState("");
  const [review, setReview] = useState<SkillSelectionReview>();
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");
  const generation = useRef(0);
  function clear() {
    ++generation.current; setPrompt(""); setReview(undefined); setBusy(false); setNotice("");
  }
  useEffect(() => {
    ++generation.current; setPrompt(""); setReview(undefined); setBusy(false); setNotice("");
    return () => { ++generation.current; };
  }, [name, connected]);
  async function inspect() {
    if (!connected || busy || !prompt.trim()) return;
    const ticket = ++generation.current;
    setBusy(true); setReview(undefined); setNotice("");
    try {
      const result = await invoke<{ review: unknown }>("backend_skill_selection_review", { name, prompt });
      const next = requireSkillSelectionReview(result.review, name);
      if (ticket === generation.current) setReview(next);
    } catch {
      if (ticket === generation.current) setNotice("The current local package could not be reviewed.");
    } finally { if (ticket === generation.current) setBusy(false); }
  }
  return <details className="candidate" onToggle={event => { if (!event.currentTarget.open) clear(); }}>
    <summary>Explain selection for an example prompt</summary>
    <p>Check the current package and name matching locally. No provider is contacted, no credentials are checked, and the prompt is not saved.</p>
    <label>Example prompt<textarea rows={3} maxLength={4000} value={prompt}
      onChange={event => { ++generation.current; setPrompt(event.target.value); setReview(undefined); setBusy(false); setNotice(""); }} /></label>
    <button type="button" disabled={!connected || busy || !prompt.trim()} onClick={() => void inspect()}>
      {busy ? "Checking locally…" : "Review local selection"}
    </button>
    <button type="button" onClick={clear}>Clear example and review</button>
    {review && <section aria-label="Local selection result">
      <p>Package SHA-256 <code>{review.package_sha256}</code></p>
      <p>Name match: {review.name_matches ? "yes" : "no"}.</p>
      {review.other_enabled_matches && <p>Other enabled name matches: {review.other_enabled_matches.join(", ") || "none"}
        {review.other_enabled_match_count! > review.other_enabled_matches.length ? ` (${review.other_enabled_match_count} total)` : ""}.
        Each still requires its own runtime checks.</p>}
      {review.blockers.length ? <ul>{review.blockers.map(reason => <li key={reason}>{REASONS[reason]}</li>)}</ul>
        : <p>Package and name checks passed for this snapshot.</p>}
      <p>Declared permissions: {review.permission_count}. Credential requirements: {review.credential_count}.
        {" "}Actual runtime permission and credential checks still apply before use.</p>
    </section>}
    {notice && <p role="status">{notice}</p>}
  </details>;
}
