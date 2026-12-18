export type StudioMatrixCriterion = {
  label: string;
  weight: number;
  scores: Array<number | null>;
  note: string;
};

export type StudioMatrix = {
  title: string;
  options: string[];
  criteria: StudioMatrixCriterion[];
};

export type StudioMatrixScore = { option: string; weighted: number; maximum: number };

function plainText(value: string) {
  return value.replace(/[\u0000-\u001f\u007f]+/g, " ").replace(/\s+/g, " ").trim();
}

function markdownText(value: string) {
  return plainText(value)
    .replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;")
    .replace(/([\\`*_{}\[\]()#+\-.!|])/g, "\\$1");
}

export function validateStudioMatrix(matrix: StudioMatrix): StudioMatrix {
  const title = plainText(matrix.title);
  const options = matrix.options.map(plainText);
  if (!title || title.length > 100 || options.length < 2 || options.length > 5 ||
      options.some((item) => !item || item.length > 80) ||
      new Set(options.map((item) => item.toLowerCase())).size !== options.length ||
      matrix.criteria.length < 1 || matrix.criteria.length > 12) {
    throw new Error("Enter a title, two to five distinct options and one to twelve criteria.");
  }
  const criteria = matrix.criteria.map((criterion) => {
    const label = plainText(criterion.label);
    const note = plainText(criterion.note);
    if (!label || label.length > 100 || note.length > 400 ||
        !Number.isInteger(criterion.weight) || criterion.weight < 1 || criterion.weight > 5 ||
        criterion.scores.length !== options.length ||
        criterion.scores.some((score) => score === null || !Number.isInteger(score) || score < 0 || score > 5)) {
      throw new Error("Complete every criterion, weight and option score before saving.");
    }
    return { label, note, weight: criterion.weight, scores: criterion.scores as number[] };
  });
  if (new Set(criteria.map((item) => item.label.toLowerCase())).size !== criteria.length) {
    throw new Error("Criterion names must be distinct.");
  }
  return { title, options, criteria };
}

export function scoreStudioMatrix(matrix: StudioMatrix): StudioMatrixScore[] {
  const checked = validateStudioMatrix(matrix);
  const maximum = checked.criteria.reduce((total, criterion) => total + 5 * criterion.weight, 0);
  return checked.options.map((option, index) => ({
    option,
    weighted: checked.criteria.reduce((total, criterion) => total + criterion.weight * (criterion.scores[index] as number), 0),
    maximum,
  }));
}

export function renderStudioMatrixMarkdown(matrix: StudioMatrix): string {
  const checked = validateStudioMatrix(matrix);
  const scores = scoreStudioMatrix(checked);
  const lines = [
    `# ${markdownText(checked.title)}`,
    "",
    "This local decision matrix contains user-entered scores and notes. Totals are deterministic arithmetic, not verified evidence or AI confidence. Review each input before relying on it. No provider was contacted to create this artefact.",
    "",
    "## Options",
    ...checked.options.map((option, index) => `${index + 1}. ${markdownText(option)}`),
    "",
    "## Criteria and scores",
  ];
  checked.criteria.forEach((criterion) => {
    lines.push("", `### ${markdownText(criterion.label)}`, `Weight: ${criterion.weight} (user-entered)`);
    checked.options.forEach((option, index) => lines.push(`- ${markdownText(option)}: ${criterion.scores[index]}/5`));
    if (criterion.note) lines.push(`Note: ${markdownText(criterion.note)}`);
  });
  lines.push("", "## Weighted totals", ...scores.map((score) => `- ${markdownText(score.option)}: ${score.weighted}/${score.maximum}`), "");
  return lines.join("\n");
}
