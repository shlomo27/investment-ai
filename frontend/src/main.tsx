import React from "react";
import ReactDOM from "react-dom/client";
import { Provider } from "react-redux";
import { store } from "./store";
import App from "./App";
import "./index.css";
import { isNative } from "./platform";

// Inside the installed app, pinch zooms the screen (zoomEnabled in
// capacitor.config.ts) and a double-tap does nothing: it zoomed in or out
// unpredictably, and a pinch is the gesture people expect to control.
if (isNative()) {
  document.documentElement.classList.add("native-app");
}

// A page loaded before a deploy still references the previous build's file
// names; the server no longer has them, so the first on-demand load (Google
// sign-in, push, purchases) failed with "Failed to fetch dynamically imported
// module". Reload once to pick up the current build. The session flag stops
// a loop if the file is genuinely missing.
const RELOAD_FLAG = "stale-build-reload";
const reloadForNewBuild = () => {
  try {
    if (sessionStorage.getItem(RELOAD_FLAG)) return;
    sessionStorage.setItem(RELOAD_FLAG, "1");
  } catch {
    /* storage unavailable: still reload once per page */
  }
  window.location.reload();
};
window.addEventListener("vite:preloadError", (event) => {
  event.preventDefault();
  reloadForNewBuild();
});
window.addEventListener("unhandledrejection", (event) => {
  const msg = String((event as PromiseRejectionEvent).reason?.message ?? "");
  if (/dynamically imported module|Importing a module script failed/i.test(msg)) reloadForNewBuild();
});
// A successful load clears the flag, so a later deploy can reload again.
window.addEventListener("load", () => {
  setTimeout(() => {
    try { sessionStorage.removeItem(RELOAD_FLAG); } catch { /* ignore */ }
  }, 10000);
});
(window as any).__reloadForNewBuild = reloadForNewBuild;

ReactDOM.createRoot(document.getElementById("root")!).render(
  <React.StrictMode>
    <Provider store={store}>
      <App />
    </Provider>
  </React.StrictMode>
);
