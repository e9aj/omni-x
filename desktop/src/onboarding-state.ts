export type OnboardingState = {
  version: 1;
  step: number;
  completed: boolean;
  skipped: boolean;
  tutorialSeen: boolean;
};

export const ONBOARDING_KEY = "omnix-onboarding-state";
export const defaultOnboardingState: OnboardingState = {
  version: 1, step: 0, completed: false, skipped: false, tutorialSeen: false,
};

export function readOnboardingState(source: string | null): OnboardingState {
  if (!source) return { ...defaultOnboardingState };
  try {
    const value = JSON.parse(source) as Partial<OnboardingState>;
    const step = value.step;
    if (value.version !== 1 || typeof step !== "number") return { ...defaultOnboardingState };
    if (!Number.isInteger(step) || step < 0 || step > 6
      || typeof value.completed !== "boolean" || typeof value.skipped !== "boolean"
      || typeof value.tutorialSeen !== "boolean") return { ...defaultOnboardingState };
    return { version: 1, step, completed: value.completed, skipped: value.skipped, tutorialSeen: value.tutorialSeen };
  } catch { return { ...defaultOnboardingState }; }
}

export function writeOnboardingState(state: OnboardingState): void {
  try { localStorage.setItem(ONBOARDING_KEY, JSON.stringify(state)); } catch { /* local preference persistence is best effort */ }
}
