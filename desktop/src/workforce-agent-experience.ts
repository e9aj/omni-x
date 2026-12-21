import type { WorkforceLearning } from "./workforce-learning-types";

export type SavedAgentExperience = WorkforceLearning["agents"][number];

/** Filter only the saved evidence supplied by the existing learning view. */
export function agentExperiencePage(agents: SavedAgentExperience[], query: string, page: number) {
  const needle = query.trim().toLocaleLowerCase("en-GB");
  const matches = agents.filter(agent => [agent.team_name, agent.role, agent.agent_id,
    agent.workforce_revision].some(value => value.toLocaleLowerCase("en-GB").includes(needle)));
  const pageCount = Math.max(1, Math.ceil(matches.length / 10));
  const current = Math.max(0, Math.min(Number.isSafeInteger(page) ? page : 0, pageCount - 1));
  return { rows: matches.slice(current * 10, (current + 1) * 10), total: matches.length, page: current, pageCount };
}
