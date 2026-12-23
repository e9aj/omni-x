export type RecoveryTaskState = "completed" | "failed" | "cancelled";
type RecoveryTask = { id: string; parent_id: string | null; state: string };

/** Filter saved metadata locally, preserving the original task identities and order. */
export function filterRecoveryTasks<T extends RecoveryTask>(
  tasks: T[], state: "all" | RecoveryTaskState, query: string, rootsOnly: boolean,
): T[] {
  const search = query.trim().toLowerCase();
  return tasks.filter(task =>
    (state === "all" || task.state === state) &&
    (!rootsOnly || task.parent_id === null) &&
    (!search || task.id.toLowerCase().includes(search) || task.parent_id?.toLowerCase().includes(search)));
}
