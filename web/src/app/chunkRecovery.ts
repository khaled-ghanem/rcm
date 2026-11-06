const RETRY_KEY = "rcm.chunkReloadAt";
const RETRY_WINDOW_MS = 60_000;
const LOAD_ERROR = /Failed to fetch dynamically imported module|Importing a module script failed|error loading dynamically imported module|Unable to preload CSS|Loading chunk .+ failed/i;

/** A cached sign-in page may refer to a chunk from a previous release. Refresh once, keeping the session. */
export function installChunkRecovery(reload = () => window.location.reload()): () => void {
  const recover = (event: Event) => {
    const payload = (event as Event & { payload?: unknown }).payload;
    const message = payload instanceof Error ? payload.message : typeof payload === "string" ? payload : "";
    if (!LOAD_ERROR.test(message) || !navigator.onLine) return;
    try {
      const now = Date.now();
      const previous = Number(window.sessionStorage.getItem(RETRY_KEY));
      if (previous > 0 && now - previous >= 0 && now - previous < RETRY_WINDOW_MS) return;
      // Without a saved guard, a refresh could loop when storage is blocked or the connection keeps failing.
      window.sessionStorage.setItem(RETRY_KEY, String(now));
    } catch { return; }
    reload();
  };
  window.addEventListener("vite:preloadError", recover);
  return () => window.removeEventListener("vite:preloadError", recover);
}
