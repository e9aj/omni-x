export type StudioBrainCopy = { title: string; content: string; sourcePath: string; provenance: string };

export function prepareStudioBrainCopy(path: string, content: string): StudioBrainCopy {
  if (typeof path !== "string" || !path || path.length > 400 || /^[A-Za-z]:/.test(path) || path.startsWith("/") ||
      path.split(/[\\/]/).some((part) => !part || part === "." || part === "..") || /[\u0000-\u001f\u007f]/.test(path)) {
    throw new Error("Select a valid saved Brain note before opening a Studio copy.");
  }
  if (typeof content !== "string" || !content.trim() || content.length > 100_000) {
    throw new Error("The saved Brain note must contain 1–100,000 characters to copy into Studio.");
  }
  const leaf = path.split(/[\\/]/).at(-1) ?? "";
  const title = leaf.replace(/\.md$/i, "").replace(/[\u0000-\u001f#\u007f]/g, " ").trim().slice(0, 100) || "Brain note copy";
  // JSON quoting prevents a filename from adding Markdown lines; backticks
  // are escaped so the displayed source stays inside one code span.
  const quotedPath = JSON.stringify(path).replaceAll("`", "\\u0060")
    .replaceAll("\u2028", "\\u2028").replaceAll("\u2029", "\\u2029");
  return {
    title,
    content,
    sourcePath: path,
    provenance: `Copied from saved local Brain note: \`${quotedPath}\`. This is an editable copy of untrusted note content, not an agent instruction or verified claim. The source note remains unchanged.`,
  };
}
