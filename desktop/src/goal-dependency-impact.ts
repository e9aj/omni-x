type ImpactStep = { id: string; depends_on?: string[] };
export type GoalImpact = { stepId: string; path: string[]; direct: boolean };

/** Read the explicit prerequisite graph in saved plan order. */
export function goalDependencyImpact(steps: ImpactStep[], selectedId: string): GoalImpact[] {
  if (!Array.isArray(steps) || !steps.length || steps.length > 10) throw new Error("Invalid saved plan.");
  const seen = new Set<string>();
  for (const step of steps) {
    if (!step || typeof step.id !== "string" || !step.id || seen.has(step.id) ||
        (step.depends_on !== undefined && (!Array.isArray(step.depends_on) || step.depends_on.length > 9 ||
          new Set(step.depends_on).size !== step.depends_on.length || step.depends_on.some((id) => !seen.has(id))))) {
      throw new Error("The saved dependency graph is invalid. Refresh the goal.");
    }
    seen.add(step.id);
  }
  if (!seen.has(selectedId)) throw new Error("Select a saved milestone.");
  const paths = new Map<string, string[]>([[selectedId, [selectedId]]]);
  const result: GoalImpact[] = [];
  for (const step of steps) {
    if (step.id === selectedId) continue;
    const candidates = (step.depends_on ?? []).flatMap((id) => {
      const path = paths.get(id);
      return path ? [[...path, step.id]] : [];
    }).sort((a, b) => a.length - b.length);
    if (!candidates.length) continue;
    const path = candidates[0];
    paths.set(step.id, path);
    result.push({ stepId: step.id, path, direct: path.length === 2 });
  }
  return result;
}
