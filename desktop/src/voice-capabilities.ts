export type VoiceCapabilities = {
  local_stt: boolean;
  local_tts: boolean;
  audio_devices: boolean;
  wake_word: boolean;
  remote_upload: boolean;
};
export const voiceCapabilityLabels: Record<keyof VoiceCapabilities, string> = {
  audio_devices: "Audio support", local_stt: "Dictation engine", local_tts: "Speech engine",
  remote_upload: "Remote upload", wake_word: "Wake word",
};
