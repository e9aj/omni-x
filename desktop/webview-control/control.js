// Fixed hosted diagnostic marker, independent of the UI Automation tree.
window.addEventListener("load", () => {
  requestAnimationFrame(() => {
    const input = document.querySelector('textarea[aria-label="WebView control input"]');
    if (input && !input.disabled && input.getClientRects().length && window.__TAURI_INTERNALS__?.invoke) {
      void window.__TAURI_INTERNALS__.invoke("control_document_ready").catch(() => {});
    }
  });
});
