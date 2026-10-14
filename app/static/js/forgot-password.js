"use strict";
const { api } = window.IssueDeskApi;
const form = document.getElementById("forgot-form");
const submit = document.getElementById("submit");

api("/api/auth/config").then((config) => {
  if (config.password_reset_email_enabled) return;
  const warning = document.getElementById("mail-warning");
  warning.hidden = false;
  warning.textContent = "Password-reset email is not configured on this instance. Ask the administrator to set SMTP_USER and SMTP_PASSWORD.";
}).catch(() => {});

form.addEventListener("submit", async (event) => {
  event.preventDefault();
  const error = document.getElementById("error");
  const status = document.getElementById("status");
  error.textContent = "";
  status.textContent = "";
  if (!form.reportValidity()) return;
  submit.disabled = true;
  status.textContent = "Submitting request…";
  try {
    const result = await api("/api/auth/forgot-password", {
      method: "POST", body: { email: document.getElementById("email").value.trim() },
    });
    status.textContent = result.message;
    form.reset();
  } catch (ex) {
    status.textContent = "";
    error.textContent = ex.message || "We could not process the request. Try again later.";
  } finally { submit.disabled = false; }
});
