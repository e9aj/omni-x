import { useEffect, useRef, useState } from "react";
import { invoke } from "@tauri-apps/api/core";

type Field = "prompt" | "result" | "error";
type Task = { id: string; parent_id: string | null; state: "failed" | "cancelled";
  fields: Record<Field, "available" | "empty" | "withheld"> };
type Inspection = { goal_id: string; step_id: string; job_id: string; proposal_sha256: string;
  inspection_sha256: string; tasks: Task[] };
type Page = { goal_id: string; step_id: string; job_id: string; proposal_sha256: string;
  inspection_sha256: string; task_id: string; field: Field; offset: number; text: string; next_offset: number | null };
const fields: Field[] = ["prompt", "result", "error"];
const id = (value: unknown): value is string => typeof value === "string" && /^[0-9a-f-]{36}$/.test(value);
const digest = (value: unknown): value is string => typeof value === "string" && /^[0-9a-f]{64}$/.test(value);

export default function GoalSpecialistInspection({ goalId, stepId, jobId, treeSha256, disabled }: {
  goalId: string; stepId: string; jobId: string; treeSha256: string; disabled: boolean;
}) {
  const [inspection, setInspection] = useState<Inspection>();
  const [page, setPage] = useState<Page>();
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");
  const generation = useRef(0);
  useEffect(() => {
    ++generation.current;
    setInspection(undefined); setPage(undefined); setBusy(false); setNotice("");
    return () => { ++generation.current; };
  }, [goalId, stepId, jobId, treeSha256]);
  const binding = { kind: "milestone_tree", goal_id: goalId, step_id: stepId, job_id: jobId, proposal_sha256: treeSha256 };
  const matches = (r: Inspection | Page) => r?.goal_id === goalId && r.step_id === stepId &&
    r.job_id === jobId && r.proposal_sha256 === treeSha256 && digest(r.inspection_sha256);
  async function list() {
    if (disabled || busy) return;
    const ticket = ++generation.current;
    setBusy(true); setInspection(undefined); setPage(undefined); setNotice("");
    try {
      const result = await invoke<Inspection>("backend_goal_recovery_inspection", { requestBody: { ...binding, action: "list" } });
      if (!matches(result) || !Array.isArray(result.tasks) || !result.tasks.length || result.tasks.length > 128 ||
          new Set(result.tasks.map(t => t.id)).size !== result.tasks.length ||
          !result.tasks.every(t => id(t.id) && (t.parent_id === null || id(t.parent_id)) &&
            ["failed", "cancelled"].includes(t.state) && fields.every(f => ["available", "empty", "withheld"].includes(t.fields?.[f])))) {
        throw new Error("Invalid specialist inspection");
      }
      if (ticket === generation.current) setInspection(result);
    } catch { if (ticket === generation.current) setNotice("The specialist tree changed or is unavailable. Reload the milestone result."); }
    finally { if (ticket === generation.current) setBusy(false); }
  }
  async function read(taskId: string, field: Field, offset = 0) {
    if (disabled || busy || !inspection) return;
    const ticket = ++generation.current;
    setBusy(true); setPage(undefined); setNotice("");
    try {
      const result = await invoke<Page>("backend_goal_recovery_inspection", { requestBody: {
        ...binding, action: "page", inspection_sha256: inspection.inspection_sha256, task_id: taskId, field, offset,
      } });
      const length = typeof result.text === "string" ? Array.from(result.text).length : 0;
      if (!matches(result) || result.inspection_sha256 !== inspection.inspection_sha256 || result.task_id !== taskId ||
          result.field !== field || result.offset !== offset || !length || length > 4000 ||
          result.next_offset !== null && (length !== 4000 || result.next_offset !== offset + length)) {
        throw new Error("Invalid specialist page");
      }
      if (ticket === generation.current) setPage(result);
    } catch {
      if (ticket === generation.current) {
        setInspection(undefined); setNotice("The specialist inspection changed. Reload the milestone result.");
      }
    } finally { if (ticket === generation.current) setBusy(false); }
  }
  return <details className="candidate">
    <summary>Inspect incomplete specialist tasks</summary>
    <p className="muted">Read the exact saved task records locally before deciding whether the root result is sufficient.
      Text may contain private information. Recognised credentials and oversized fields are withheld. This does not verify external effects.</p>
    <button type="button" disabled={disabled || busy} onClick={() => void list()}>{inspection ? "Reload specialist list" : "Load specialist list"}</button>
    {inspection && <ul>{inspection.tasks.map(task => <li key={task.id}>
      <p><code>{task.id}</code> · {task.state}</p>
      {fields.map(field => <button type="button" key={field} disabled={disabled || busy || task.fields[field] !== "available"}
        onClick={() => void read(task.id, field)}>View {field}{task.fields[field] !== "available" ? ` · ${task.fields[field]}` : ""}</button>)}
    </li>)}</ul>}
    {page && <section aria-label="Saved specialist text">
      <p>{page.field} · {page.task_id} · character {page.offset}</p>
      <textarea aria-label="Saved specialist text" readOnly rows={8} value={page.text} />
      <button type="button" disabled={disabled || busy || page.offset === 0} onClick={() => void read(page.task_id, page.field, Math.max(0, page.offset - 4000))}>Previous page</button>
      <button type="button" disabled={disabled || busy || page.next_offset === null} onClick={() => { if (page.next_offset !== null) void read(page.task_id, page.field, page.next_offset); }}>Next page</button>
      <button type="button" onClick={() => setPage(undefined)}>Clear displayed text</button>
    </section>}
    {notice && <p role="status">{notice}</p>}
  </details>;
}
