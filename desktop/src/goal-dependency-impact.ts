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

/** Show which earlier milestones would contribute bounded evidence to this one. */
export function goalDependencyHandoff(steps: ImpactStep[], selectedId: string): Array<{ stepId: string; relation: "direct" | "transitive" | "recent" }> {
  goalDependencyImpact(steps, selectedId); // Validate the complete saved graph first.
  const index = steps.findIndex((step) => step.id === selectedId);
  const direct = new Set(steps[index].depends_on ?? []);
  const ancestors = new Set(direct);
  for (let i = index - 1; i >= 0; i--) {
    if (ancestors.has(steps[i].id)) for (const id of steps[i].depends_on ?? []) ancestors.add(id);
  }
  return steps.slice(0, index).flatMap((step, i) => ancestors.has(step.id) || i >= index - 3
    ? [{ stepId: step.id, relation: direct.has(step.id) ? "direct" as const :
      ancestors.has(step.id) ? "transitive" as const : "recent" as const }] : []);
}

/** Direct graph neighbours for navigating a verified saved plan. */
export function goalDependencyNeighbours(steps: ImpactStep[], selectedId: string): { before: string[]; after: string[] } {
  goalDependencyImpact(steps, selectedId);
  const selected = steps.find(step => step.id === selectedId)!;
  return {
    before: [...(selected.depends_on ?? [])],
    after: steps.filter(step => step.depends_on?.includes(selectedId)).map(step => step.id),
  };
}
