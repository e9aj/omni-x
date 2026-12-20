export function diagnosisPageOffset(current: number, next: number | null, direction: "previous" | "next") {
  if (!Number.isSafeInteger(current) || current < 0 || current > 1000 || current % 50 !== 0) return null;
  if (direction === "previous") return current > 0 ? current - 50 : null;
  return next === current + 50 && next <= 1000 ? next : null;
}
