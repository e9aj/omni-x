import { invoke } from "@tauri-apps/api/core";
import { useRef, useState } from "react";

/** Native code chooses the destination and validates the supported JSON format. */
export function useMeetingJsonSave() {
  const pending = useRef(false);
  const [saving, setSaving] = useState(false);
  async function save(json: string): Promise<boolean | undefined> {
    if (pending.current) return undefined;
    pending.current = true;
    setSaving(true);
    try {
      if (!json || new TextEncoder().encode(json).byteLength > 128 * 1024) throw new Error("Invalid export size.");
      return await invoke<boolean>("save_reviewed_meeting_json", { json });
    } finally {
      pending.current = false;
      setSaving(false);
    }
  }
  return { saving, save };
}
