export type LocalStudioMarkdown = { title: string; content: string };

export function studioMarkdownSnapshot(title: string, content: string): LocalStudioMarkdown {
  if (typeof title !== "string" || !title.trim() || title.length > 100 || /[\u0000-\u001f\u007f]/.test(title) ||
      typeof content !== "string" || !content.trim() || content.length > 100_000 || content.includes("\0")) {
    throw new Error("Enter a valid title and 1–100,000 characters of Markdown.");
  }
  return { title: title.trim(), content };
}

export async function readStudioMarkdown(file: Pick<File, "name" | "size" | "arrayBuffer">): Promise<LocalStudioMarkdown> {
  if (!/\.md$/i.test(file.name) || file.size < 1 || file.size > 400_000) throw new Error("Choose a Markdown file of at most 400 KB.");
  const bytes = await file.arrayBuffer();
  if (bytes.byteLength !== file.size || bytes.byteLength > 400_000) throw new Error("The selected file size changed.");
  const content = new TextDecoder("utf-8", { fatal: true }).decode(bytes);
  const title = file.name.replace(/\.md$/i, "").replace(/^omnix-studio-/, "").replace(/[^\p{L}\p{N} _-]/gu, " ").trim().slice(0, 100) || "Imported Markdown";
  return studioMarkdownSnapshot(title, content);
}

export function studioMarkdownFilename(title: string): string {
  const safe = title.replace(/[^a-zA-Z0-9_-]+/g, "-").replace(/^-+|-+$/g, "").slice(0, 70) || "draft";
  return `omnix-studio-${safe}.md`;
}
