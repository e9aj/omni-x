export type ScreenOcrPrerequisites = {
  pillow: boolean;
  pytesseract: boolean;
  tesseract_executable: boolean;
  status: "detected" | "missing_python_packages" | "missing_engine";
  manual_transcription: true;
};

export function parseScreenOcrPrerequisites(value: unknown): ScreenOcrPrerequisites {
  if (!value || typeof value !== "object" || Array.isArray(value)) throw new Error("Local OCR prerequisite check was invalid.");
  const result = value as Record<string, unknown>;
  const expected = result.pillow && result.pytesseract && result.tesseract_executable ? "detected" :
    !result.pillow || !result.pytesseract ? "missing_python_packages" : "missing_engine";
  if (Object.keys(result).sort().join(",") !== "manual_transcription,pillow,pytesseract,status,tesseract_executable" ||
      typeof result.pillow !== "boolean" || typeof result.pytesseract !== "boolean" ||
      typeof result.tesseract_executable !== "boolean" || result.manual_transcription !== true ||
      result.status !== expected) throw new Error("Local OCR prerequisite check was invalid.");
  return result as ScreenOcrPrerequisites;
}

export function screenOcrPrerequisiteMessage(result: ScreenOcrPrerequisites): string {
  if (result.status === "detected") return "Pillow, pytesseract and a Tesseract executable were detected locally. This does not prove OCR will succeed; you can also transcribe the image manually.";
  const missing = [!result.pillow && "Pillow", !result.pytesseract && "pytesseract", !result.tesseract_executable && "Tesseract executable"].filter(Boolean).join(", ");
  return `Local OCR prerequisites were not detected: ${missing}. You can transcribe the reviewed image manually without installing anything.`;
}
