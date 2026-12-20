/** Open the workspace on the first frame, or immediately if scheduling fails. */
export function scheduleWorkspaceFrame(
  requestFrame: (callback: FrameRequestCallback) => number,
  cancelFrame: (handle: number) => void,
  onFrame: () => void,
  onUnavailable: () => void,
): () => void {
  let active = true;
  let frame: number | undefined;
  try {
    frame = requestFrame(() => {
      if (!active) return;
      active = false;
      onFrame();
    });
  } catch {
    active = false;
    onUnavailable();
  }
  return () => {
    active = false;
    if (frame !== undefined) cancelFrame(frame);
  };
}

/** Run optional local work after the workspace has had an opportunity to paint. */
export function scheduleDeferredWorkspaceWork(
  requestFrame: (callback: FrameRequestCallback) => number,
  cancelFrame: (handle: number) => void,
  setTimer: (callback: () => void) => number,
  clearTimer: (handle: number) => void,
  work: () => void,
): () => void {
  let active = true;
  let frame: number | undefined;
  let timer: number | undefined;
  const run = () => { if (active) { active = false; work(); } };
  const queue = () => { if (active) timer = setTimer(run); };
  try { frame = requestFrame(queue); }
  catch { queue(); }
  return () => {
    active = false;
    if (frame !== undefined) cancelFrame(frame);
    if (timer !== undefined) clearTimer(timer);
  };
}
