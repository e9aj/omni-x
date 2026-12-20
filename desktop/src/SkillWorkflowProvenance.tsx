export default function SkillWorkflowProvenance({ review }: { review: unknown }) {
  if (!review || typeof review !== "object") return null;
  const r = review as { sha256?: unknown; workflow_provenance?: unknown; workflow_source_status?: unknown };
  if (!r.workflow_provenance || typeof r.workflow_provenance !== "object") return null;
  const p = r.workflow_provenance as Record<string, unknown>;
  const hash = (v: unknown): v is string => typeof v === "string" && /^[a-f0-9]{64}$/.test(v);
  if (typeof p.workflow_id !== "string" || !/^[a-f0-9-]{36}$/.test(p.workflow_id) || !hash(p.definition_sha256) || !hash(p.outcome_sha256) || !hash(p.skill_sha256)) return null;
  return <section aria-label="Recorded workflow skill source">
    <h4>Recorded workflow source</h4>
    <p>Workflow <code>{p.workflow_id}</code></p>
    <p>Definition <code>{p.definition_sha256}</code> · outcomes <code>{p.outcome_sha256}</code></p>
    <p>Created package <code>{p.skill_sha256}</code> · {r.sha256 === p.skill_sha256 ? "matches this package" : "differs from this package"}.</p>
    <p role="status">Source evidence · {r.workflow_source_status === "current" ? "matches the current recorded runs" :
      r.workflow_source_status === "changed" ? "changed since creation" : "cannot currently be verified"}.</p>
    <p className="muted">This record identifies the reviewed source at creation. It does not verify current workflow results or authorise enablement.</p>
  </section>;
}
