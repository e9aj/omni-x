export type VoiceCapabilities = {
  local_stt: boolean;
  local_tts: boolean;
  audio_devices: boolean;
  wake_word: boolean;
  remote_upload: boolean;
};
export type VoiceInputDevice = { index: number; name: string; hostapi: number };

/** Only retain identities that can be rechecked before opening an input stream. */
export function voiceInputDevices(value: unknown): VoiceInputDevice[] {
  if (!Array.isArray(value) || value.length > 128) throw new Error("Local input device list is invalid.");
  const seen = new Set<number>();
  return value.map((item: unknown) => {
    if (!item || typeof item !== "object") throw new Error("Local input device list is invalid.");
    const { index, name, hostapi } = item as Record<string, unknown>;
    if (!Number.isSafeInteger(index) || (index as number) < 0 || seen.has(index as number) ||
        typeof name !== "string" || !name.trim() || name.length > 200 ||
        !Number.isSafeInteger(hostapi) || (hostapi as number) < 0) throw new Error("Local input device list is invalid.");
    seen.add(index as number);
    return { index: index as number, name, hostapi: hostapi as number };
  });
}
export const voiceCapabilityLabels: Record<keyof VoiceCapabilities, string> = {
  audio_devices: "Audio support", local_stt: "Dictation engine", local_tts: "Speech engine",
  remote_upload: "Remote upload", wake_word: "Wake word",
};
