import { useEffect, useRef, useState } from "react";
import { invoke } from "@tauri-apps/api/core";
import { filterRecoveryTasks, type RecoveryTaskState } from "./goal-recovery-task-filter";

type Field = "prompt" | "result" | "error";
type Task = { id: string; parent_id: string | null; state: string; fields: Record<Field, "available" | "empty" | "withheld"> };
type Inspection = { goal_id: string; proposal_sha256: string; inspection_sha256: string; tasks: Task[] };
type Page = { goal_id: string; proposal_sha256: string; inspection_sha256: string; task_id: string; field: Field; offset: number; text: string; next_offset: number | null };
const fields: Field[] = ["prompt", "result", "error"];
const id = (value: unknown): value is string => typeof value === "string" && /^[0-9a-f-]{36}$/.test(value);
const digest = (value: unknown): value is string => typeof value === "string" && /^[0-9a-f]{64}$/.test(value);

export default function GoalRecoveryInspection({ goalId, proposalSha256, disabled }: {
  goalId: string; proposalSha256: string; disabled: boolean;
}) {
  const [inspection, setInspection] = useState<Inspection>();
  const [page, setPage] = useState<Page>();
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");
  const [taskState, setTaskState] = useState<"all" | RecoveryTaskState>("all");
  const [query, setQuery] = useState("");
  const [rootsOnly, setRootsOnly] = useState(false);
  const [pageIndex, setPageIndex] = useState(0);
  const matching = filterRecoveryTasks(inspection?.tasks ?? [], taskState, query, rootsOnly);
  const visible = matching.slice(pageIndex * 20, pageIndex * 20 + 20);
  const generation = useRef(0);
  useEffect(() => {
    ++generation.current;
    setInspection(undefined); setPage(undefined); setBusy(false); setNotice("");
    setTaskState("all"); setQuery(""); setRootsOnly(false); setPageIndex(0);
    return () => { ++generation.current; };
  }, [goalId, proposalSha256, disabled]);

  async function list() {
    if (disabled || busy) return;
    const ticket = ++generation.current;
    setBusy(true); setInspection(undefined); setPage(undefined); setNotice(""); setPageIndex(0);
    try {
      const result = await invoke<Inspection>("backend_goal_recovery_inspection", { requestBody: {
        action: "list", goal_id: goalId, proposal_sha256: proposalSha256,
      } });
      if (result.goal_id !== goalId || result.proposal_sha256 !== proposalSha256 || !digest(result.inspection_sha256) ||
          !Array.isArray(result.tasks) || !result.tasks.length || result.tasks.length > 128 ||
          new Set(result.tasks.map((task) => task.id)).size !== result.tasks.length ||
          !result.tasks.every((task) => id(task.id) && (task.parent_id === null || id(task.parent_id)) &&
            ["completed", "failed", "cancelled"].includes(task.state) &&
            fields.every((field) => ["available", "empty", "withheld"].includes(task.fields?.[field])))) {
        throw new Error("Invalid saved task inspection.");
      }
      if (ticket === generation.current) setInspection(result);
    } catch (error) { if (ticket === generation.current) setNotice(String(error)); }
    finally { if (ticket === generation.current) setBusy(false); }
  }

  async function read(task: string, field: Field, offset = 0) {
    if (disabled || busy || !inspection) return;
    const ticket = ++generation.current;
    setBusy(true); setPage(undefined); setNotice("");
    try {
      const result = await invoke<Page>("backend_goal_recovery_inspection", { requestBody: {
        action: "page", goal_id: goalId, proposal_sha256: proposalSha256,
        inspection_sha256: inspection.inspection_sha256, task_id: task, field, offset,
      } });
      const length = typeof result.text === "string" ? Array.from(result.text).length : 0;
      if (result.goal_id !== goalId || result.proposal_sha256 !== proposalSha256 ||
          result.inspection_sha256 !== inspection.inspection_sha256 || result.task_id !== task ||
          result.field !== field || result.offset !== offset || !length || length > 4000 ||
          result.next_offset !== null && (result.next_offset !== offset + length || length !== 4000)) {
        throw new Error("Invalid saved task page.");
      }
      if (ticket === generation.current) setPage(result);
    } catch (error) {
      if (ticket === generation.current) { setInspection(undefined); setNotice(`Inspection changed. Reload it before continuing. ${String(error)}`); }
    } finally { if (ticket === generation.current) setBusy(false); }
  }

  return <details className="candidate">
    <summary>Inspect saved recovery tasks locally</summary>
    <p>Review the exact saved task tree before deciding what remains. Task text is untrusted and may contain private information. Recognised credential patterns and oversized fields are withheld. Saved records cannot establish external effects.</p>
    <button type="button" disabled={disabled || busy} onClick={() => void list()}>{inspection ? "Reload saved task list" : "Load saved task list"}</button>
    {inspection && <fieldset disabled={disabled || busy}>
      <legend>Filter saved task metadata</legend>
      <label>Task or parent ID<input value={query} maxLength={36} onChange={event => { setQuery(event.target.value); setPageIndex(0); }} /></label>
      <label>State<select value={taskState} onChange={event => { setTaskState(event.target.value as "all" | RecoveryTaskState); setPageIndex(0); }}>
        {(["all", "completed", "failed", "cancelled"] as const).map(state => <option key={state} value={state}>{state}</option>)}
      </select></label>
      <label><input type="checkbox" checked={rootsOnly} onChange={event => { setRootsOnly(event.target.checked); setPageIndex(0); }} /> Root attempts only</label>
      <p role="status">{matching.length} of {inspection.tasks.length} saved tasks · page {matching.length ? pageIndex + 1 : 0}</p>
      <button type="button" disabled={pageIndex === 0} onClick={() => setPageIndex(index => index - 1)}>Previous task page</button>
      <button type="button" disabled={(pageIndex + 1) * 20 >= matching.length} onClick={() => setPageIndex(index => index + 1)}>Next task page</button>
    </fieldset>}
    {inspection && <ul>{visible.map((task) => <li key={task.id}>
      <p><code>{task.id}</code> · {task.state}{task.parent_id ? ` · parent ${task.parent_id}` : " · root attempt"}</p>
      {fields.map((field) => <button key={field} type="button" disabled={disabled || busy || task.fields[field] !== "available"}
        onClick={() => void read(task.id, field)}>View {field}{task.fields[field] !== "available" ? ` · ${task.fields[field]}` : ""}</button>)}
    </li>)}</ul>}
    {page && <section aria-label="Saved task text">
      <p>{page.field} · task {page.task_id} · character {page.offset}</p>
      <textarea aria-label="Saved task text" readOnly rows={8} value={page.text} />
      <button type="button" disabled={disabled || busy || page.offset === 0} onClick={() => void read(page.task_id, page.field, Math.max(0, page.offset - 4000))}>Previous page</button>
      <button type="button" disabled={disabled || busy || page.next_offset === null} onClick={() => { if (page.next_offset !== null) void read(page.task_id, page.field, page.next_offset); }}>Next page</button>
    </section>}
    {notice && <p role="status">{notice}</p>}
  </details>;
}
