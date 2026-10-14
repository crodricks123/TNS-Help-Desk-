"use strict";
const { api } = window.IssueDeskApi;
const form = document.getElementById("reset-form");
const token = new URLSearchParams(window.location.search).get("token") || "";
form.addEventListener("submit", async (event) => {
  event.preventDefault();
  const error = document.getElementById("error");
  const status = document.getElementById("status");
  const button = document.getElementById("submit");
  const password = document.getElementById("password").value;
  error.textContent = "";
  status.textContent = "";
  if (!form.reportValidity()) return;
  if (!token) { error.textContent = "The reset link is missing its token. Request a new link."; return; }
  if (password !== document.getElementById("confirm-password").value) { error.textContent = "The passwords do not match."; return; }
  button.disabled = true;
  status.textContent = "Updating password…";
  try {
    const result = await api("/api/auth/reset-password", { method: "POST", body: { token, password } });
    status.textContent = result.message;
    form.hidden = true;
    window.history.replaceState({}, "", "/reset-password.html");
  } catch (ex) {
    status.textContent = "";
    error.textContent = ex.message || "This reset link is invalid or expired. Request a new one.";
  } finally { button.disabled = false; }
});
