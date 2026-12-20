export type PortableVoiceTranscript = { title: string; transcript: string };
export const VOICE_TRANSCRIPT_FILE_LIMIT = 128 * 1024;
const FORMAT = "omnix-local-voice-transcript-v1";
const STATUS = "untrusted-local-text";

function validate(value: PortableVoiceTranscript): void {
  if (!value || typeof value.title !== "string" || !value.title.trim() || value.title.length > 100 ||
      /[\u0000-\u001f\u007f-\u009f\u200b-\u200f\u202a-\u202e\u2060-\u206f]/u.test(value.title) ||
      typeof value.transcript !== "string" || !value.transcript.trim() || value.transcript.length > 20_000 ||
      /[\u0000-\u0008\u000b\u000c\u000e-\u001f\u007f-\u009f\u202a-\u202e\u2060-\u206f]/u.test(value.transcript)) {
    throw new Error("Use a title of 1–100 characters and a transcript of 1–20,000 characters without control codes.");
  }
}

/** Export only explicitly reviewed local text. No device, path or recording metadata is included. */
export function buildVoiceTranscriptFile(value: PortableVoiceTranscript): string {
  validate(value);
  const json = JSON.stringify({ format: FORMAT, status: STATUS, title: value.title, transcript: value.transcript }, null, 2);
  if (new TextEncoder().encode(json).byteLength > VOICE_TRANSCRIPT_FILE_LIMIT) throw new Error("The transcript file exceeds the local limit.");
  return json;
}

/** Accept the exact portable format only. Imported text remains untrusted and unsaved. */
export function parseVoiceTranscriptFile(json: string): PortableVoiceTranscript {
  if (typeof json !== "string" || new TextEncoder().encode(json).byteLength > VOICE_TRANSCRIPT_FILE_LIMIT) throw new Error("The transcript file exceeds the local limit.");
  let parsed: unknown;
  try { parsed = JSON.parse(json); } catch { throw new Error("The transcript file is not valid JSON."); }
  if (!parsed || typeof parsed !== "object" || Array.isArray(parsed) ||
      JSON.stringify(parsed, null, 2) !== json.replace(/\r\n/g, "\n").trimEnd()) throw new Error("Choose an unchanged OMNI-X transcript export.");
  const root = parsed as Record<string, unknown>;
  if (Object.keys(root).sort().join(",") !== "format,status,title,transcript" || root.format !== FORMAT || root.status !== STATUS) {
    throw new Error("This is not a supported OMNI-X transcript export.");
  }
  const value = { title: root.title, transcript: root.transcript } as PortableVoiceTranscript;
  validate(value);
  return value;
}
