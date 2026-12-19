export type MarkdownFence = { marker: "`" | "~"; width: number };

export function openingMarkdownFence(line: string): MarkdownFence | null {
  const match = /^(`{3,}|~{3,})(?:[^`~]*)$/.exec(line);
  if (!match) return null;
  return { marker: match[1][0] as "`" | "~", width: match[1].length };
}

export function closesMarkdownFence(line: string, fence: MarkdownFence): boolean {
  const candidate = line.trimEnd();
  return candidate.length >= fence.width && candidate.length > 0 &&
    [...candidate].every((character) => character === fence.marker);
}

export function readMarkdownCodeBlock(lines: string[], start: number): { code: string; nextIndex: number } | null {
  const fence = openingMarkdownFence(lines[start] ?? "");
  if (!fence) return null;
  const code: string[] = [];
  let index = start + 1;
  while (index < lines.length && !closesMarkdownFence(lines[index], fence)) code.push(lines[index++]);
  if (index < lines.length) index++;
  return { code: code.join("\n"), nextIndex: index };
}
