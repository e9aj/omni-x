import { useEffect, useRef, useState } from "react";
import { invoke } from "@tauri-apps/api/core";

type Review = { objective: string; provider: string; model: string; gateway: string; review_token: string; max_output_tokens: number };
type Usage = { input_tokens: number; output_tokens: number } | null;
type Draft = { source_objective: string; acceptance_criteria: string[]; method: string; usage: Usage };
const count = (n: unknown): n is number => typeof n === "number" && Number.isSafeInteger(n) && n >= 0 && n <= 2147483647;

export default function GoalModelOutline({ objective, criteria, connected, onDraft }: {
  objective: string; criteria: string; connected: boolean; onDraft: (criteria: string[], usage: Usage) => void;
}) {
  const [review, setReview] = useState<Review>();
  const [confirmed, setConfirmed] = useState(false);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");
  const current = useRef({ objective, criteria });
  current.current = { objective, criteria };
  const mounted = useRef(true);
  useEffect(() => { mounted.current = true; return () => { mounted.current = false; }; }, []);
  useEffect(() => { setReview(undefined); setConfirmed(false); }, [objective, criteria]);

  async function inspect() {
    const source = objective.trim(), previous = criteria;
    if (!connected || busy || !source || source.length > 3000) return;
    setBusy(true); setReview(undefined); setConfirmed(false); setNotice("");
    try {
      const { review: r } = await invoke<{ review: Review }>("backend_goal_model_outline", { objective: source, reviewToken: null, confirmed: false });
      if (!mounted.current) return;
      if (current.current.objective.trim() !== source || current.current.criteria !== previous) throw new Error();
      if (!r || r.objective !== source || r.provider !== "omniroute" || typeof r.model !== "string" ||
          typeof r.gateway !== "string" || !/^[A-Za-z0-9_-]{43}$/.test(r.review_token) || r.max_output_tokens !== 512) throw new Error();
      setReview(r);
    } catch { if (mounted.current) setNotice("Could not prepare a current Strict Free gateway review. Check the selected model and settings."); }
    finally { if (mounted.current) setBusy(false); }
  }

  async function generate() {
    if (!connected || busy || !confirmed || !review || objective.trim() !== review.objective) return;
    const selected = review, previous = criteria;
    setBusy(true); setNotice(""); setReview(undefined); setConfirmed(false);
    try {
      const { draft } = await invoke<{ draft: Draft }>("backend_goal_model_outline", {
        objective: selected.objective, reviewToken: selected.review_token, confirmed: true,
      });
      if (!mounted.current) return;
      if (!draft || draft.method !== "model_review" || draft.source_objective !== selected.objective ||
          !Array.isArray(draft.acceptance_criteria) || draft.acceptance_criteria.length < 2 || draft.acceptance_criteria.length > 10 ||
          !draft.acceptance_criteria.every(c => typeof c === "string" && c.trim() === c && c.length > 0 && c.length <= 500) ||
          !(draft.usage === null || (draft.usage && count(draft.usage.input_tokens) && count(draft.usage.output_tokens)))) throw new Error();
      if (current.current.objective.trim() !== selected.objective || current.current.criteria !== previous) {
        setNotice("The objective or criteria changed. The draft was not applied."); return;
      }
      onDraft(draft.acceptance_criteria, draft.usage);
    } catch { if (mounted.current) setNotice("The outline was not confirmed. Check the gateway before requesting a new review."); }
    finally { if (mounted.current) setBusy(false); }
  }

  return <section className="candidate" aria-label="Model-assisted Goal outline">
    <p className="muted">Optionally request an editable outline from the selected Strict Free gateway. Nothing is saved or started automatically.</p>
    <button type="button" disabled={!connected || busy || !objective.trim()} onClick={() => void inspect()}>Review model-assisted outline request</button>
    {review && <div>
      <p>Send this objective to {review.provider}/{review.model} via {review.gateway}. The request may consume free quota and requests a {review.max_output_tokens}-token output limit. No tools will be supplied.</p>
      <textarea aria-label="Objective to send for outline" readOnly value={review.objective} />
      <label><input type="checkbox" checked={confirmed} onChange={event => setConfirmed(event.target.checked)} /> I approve this one request{criteria.trim() ? " and replacement of the current unsaved criteria" : ""}.</label>
      <button type="button" disabled={!connected || busy || !confirmed} onClick={() => void generate()}>Send objective and draft</button>
      <button type="button" onClick={() => { setReview(undefined); setConfirmed(false); }}>Cancel review</button>
    </div>}
    {busy && <p role="status">Preparing outline…</p>}
    {notice && <p role="status">{notice}</p>}
  </section>;
}
