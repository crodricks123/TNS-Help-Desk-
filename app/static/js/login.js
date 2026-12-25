"use strict";

const { api } = window.IssueDeskApi;
const form = document.getElementById("login-form");
const error = document.getElementById("auth-error");
const status = document.getElementById("auth-status");
const button = document.getElementById("login-button");
const rolePaths = { employee: "/employee", admin: "/admin", manager: "/manager", supervisor: "/supervisor", director: "/director" };

async function enterWorkspace() {
  const me = await api("/api/me");
  window.location.replace(rolePaths[me.role] || "/");
}

async function init() {
  try {
    await enterWorkspace();
  } catch (_) {
    // Anonymous visitors stay on the login form.
  }
}

form.addEventListener("submit", async (event) => {
  event.preventDefault();
  error.textContent = "";
  status.textContent = "";
  if (!form.reportValidity()) return;
  button.disabled = true;
  status.textContent = "Signing in…";
  try {
    await api("/api/auth/login", {
      method: "POST",
      body: {
        email: document.getElementById("work-identifier").value.trim(),
        password: document.getElementById("password").value,
      },
    });
    window.IssueDeskStorage.del("devUser");
    await enterWorkspace();
  } catch (ex) {
    status.textContent = "";
    error.textContent = ex.message || "Unable to sign in. Check your Employee ID or email and password.";
  } finally {
    button.disabled = false;
  }
});

init();
