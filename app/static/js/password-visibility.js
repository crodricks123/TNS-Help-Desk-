"use strict";

document.querySelectorAll("[data-password-toggle]").forEach((button) => {
  const input = document.getElementById(button.dataset.passwordToggle);
  if (!input) return;

  const fieldName = input.labels?.[0]?.textContent.trim().toLowerCase() || "password";
  button.addEventListener("click", () => {
    const showing = input.type === "password";
    input.type = showing ? "text" : "password";
    button.textContent = showing ? "Hide" : "Show";
    button.setAttribute("aria-label", `${showing ? "Hide" : "Show"} ${fieldName}`);
    button.setAttribute("aria-pressed", String(showing));
  });
});
