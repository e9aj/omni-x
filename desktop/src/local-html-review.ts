export type LocalHtmlReview = {
  source_sha256: string; source_bytes: number; text: string; text_limited: boolean;
  outline: Array<{ type: "heading" | "link"; label: string; level?: number }>; outline_limited: boolean;
  forms: Array<{ controls: Array<{ type: string; required: boolean; disabled: boolean }> }>; forms_limited: boolean;
};

/** Reject unexpected local responses before displaying untrusted document data. */
export function parseLocalHtmlReview(value: unknown): LocalHtmlReview {
  const record = (item: unknown): item is Record<string, unknown> => !!item && typeof item === "object" && !Array.isArray(item);
  const invalid = () => new Error("The local HTML review response was invalid.");
  if (!record(value) || typeof value.source_sha256 !== "string" || !/^[a-f0-9]{64}$/.test(value.source_sha256) ||
      !Number.isSafeInteger(value.source_bytes) || (value.source_bytes as number) < 0 || (value.source_bytes as number) > 1_000_000 ||
      typeof value.text !== "string" || value.text.length > 40_000 || typeof value.text_limited !== "boolean" ||
      typeof value.outline_limited !== "boolean" || typeof value.forms_limited !== "boolean" ||
      !Array.isArray(value.outline) || value.outline.length > 100 ||
      !Array.isArray(value.forms) || value.forms.length > 50) throw invalid();
  for (const item of value.outline) {
    if (!record(item) || (item.type !== "heading" && item.type !== "link") || typeof item.label !== "string" ||
        item.label.length > 600 || (item.type === "heading" && (!Number.isInteger(item.level) ||
          (item.level as number) < 1 || (item.level as number) > 6))) throw invalid();
  }
  let count = 0;
  for (const form of value.forms) {
    if (!record(form) || !Array.isArray(form.controls) || form.controls.length > 100) throw invalid();
    count += form.controls.length;
    for (const control of form.controls) {
      if (!record(control) || typeof control.type !== "string" || !/^[a-z]{1,12}$/.test(control.type) ||
          typeof control.required !== "boolean" || typeof control.disabled !== "boolean") throw invalid();
    }
  }
  if (count > 250) throw invalid();
  return value as LocalHtmlReview;
}
