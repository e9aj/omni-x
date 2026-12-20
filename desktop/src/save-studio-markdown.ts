import { invoke } from "@tauri-apps/api/core";

export type StudioMarkdownKind = "draft" | "checklist" | "matrix";

/** Save only the exact reviewed body through the owned native new-file dialogue. */
export function saveStudioMarkdown(kind: StudioMarkdownKind, text: string): Promise<boolean> {
  if (!["draft", "checklist", "matrix"].includes(kind) || typeof text !== "string" ||
      !text.trim() || text.length > 100_000 || /\p{Cc}/u.test(text.replace(/[\n\r\t]/gu, "")) ||
      new TextDecoder("utf-8", { fatal: true }).decode(new TextEncoder().encode(text)) !== text) {
    return Promise.reject(new Error("The reviewed Studio Markdown is invalid or exceeds the supported limit."));
  }
  return invoke<boolean>("save_reviewed_studio_markdown", { kind, text });
}
