"use strict";

// Keep a visible, safe fallback if one of the workspace scripts fails to load
// or throws during startup. This avoids leaving users at an empty page shell.
function showStartupError(message) {
  const login = document.getElementById("login");
  const fatal = document.getElementById("fatal");
  const fatalMessage = document.getElementById("fatal-msg");
  if (login) login.hidden = true;
  if (fatal && fatalMessage) {
    fatal.hidden = false;
    fatalMessage.textContent = `${message || "The workspace could not start."} Reload the page. If the problem continues, contact the help desk administrator.`;
  }
}

window.addEventListener("error", (event) => {
  const isScriptLoadFailure = event.target && event.target.tagName === "SCRIPT";
  if (event.error || isScriptLoadFailure) {
    console.error("TNS Help Desk startup error", event.error || event.target.src);
    showStartupError(event.error?.message || "A workspace script could not be loaded.");
  }
}, true);

window.addEventListener("unhandledrejection", (event) => {
  console.error("TNS Help Desk startup error", event.reason);
  showStartupError(event.reason?.message || String(event.reason || "Workspace initialization failed."));
});
