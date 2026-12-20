import { useEffect, useRef } from "react";

type PreferenceStorage = Pick<Storage, "getItem" | "setItem" | "removeItem">;
type Encoder<T> = (value: T) => string | null;

export const encodePreferenceJson = (value: unknown): string => JSON.stringify(value);
export const encodeOptionalPreferenceJson = (value: unknown): string | null => value == null ? null : JSON.stringify(value);
export const encodePreferenceString = (value: boolean): string => String(value);

/** Avoid rewriting the already-loaded value during startup. Failed writes remain retryable. */
export function createPreferenceWriter<T>(key: string, initial: T, encode: Encoder<T>, storage: () => PreferenceStorage, cleanMissing = false) {
  let previous = encode(initial);
  let checkMissing = cleanMissing && previous === null;
  return (value: T): void => {
    const next = encode(value);
    if (checkMissing && next === null) {
      const target = storage();
      if (target.getItem(key) !== null) target.removeItem(key);
      checkMissing = false;
      return;
    }
    if (next === previous) return;
    const target = storage();
    if (next === null) target.removeItem(key);
    else target.setItem(key, next);
    previous = next;
    checkMissing = false;
  };
}

export function usePreferencePersistence<T>(key: string, value: T, encode: Encoder<T>, onError?: () => void, cleanMissing = false) {
  const writer = useRef<ReturnType<typeof createPreferenceWriter<T>> | null>(null);
  const error = useRef(onError);
  error.current = onError;
  if (!writer.current) writer.current = createPreferenceWriter(key, value, encode, () => localStorage, cleanMissing);
  useEffect(() => {
    try { writer.current?.(value); } catch { error.current?.(); }
  }, [value]);
}
