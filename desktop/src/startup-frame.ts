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
