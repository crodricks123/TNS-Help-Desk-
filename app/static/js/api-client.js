"use strict";

class ApiError extends Error {
  constructor(message, { status = 0, code = "request_failed", details = null } = {}) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.code = code;
    this.details = details;
  }
}

function apiMessage(payload, fallback) {
  const fieldErrors = payload && Array.isArray(payload.errors)
    ? payload.errors.map((error) => [error.field, error.message].filter(Boolean).join(": ")).filter(Boolean)
    : [];
  if (fieldErrors.length) return fieldErrors.join(" ");
  const detail = payload && payload.detail;
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail)) {
    const messages = detail.map((item) => item && item.msg).filter(Boolean);
    if (messages.length) return messages.join(" ");
  }
  return fallback;
}

function csrfToken() {
  try {
    const cookie = document.cookie.split(";").map((part) => part.trim())
      .find((part) => part.startsWith("tns_csrf="));
    return cookie ? decodeURIComponent(cookie.slice("tns_csrf=".length)) : "";
  } catch (_) {
    return "";
  }
}

/** One fetch/error boundary for all browser features. */
async function requestApi(path, options = {}) {
  const normalizedPath = path.startsWith("/api/") || path === "/api"
    ? path
    : `/api${path.startsWith("/") ? path : `/${path}`}`;
  const headers = new Headers(options.headers || {});
  const hasBody = options.body !== undefined;
  if (hasBody && !headers.has("Content-Type")) headers.set("Content-Type", "application/json");
  if (!["GET", "HEAD", "OPTIONS", "TRACE"].includes((options.method || "GET").toUpperCase())) {
    const token = csrfToken();
    if (token) headers.set("X-CSRF-Token", token);
  }

  try {
    const devUser = window.IssueDeskStorage?.get("devUser");
    if (devUser) headers.set("X-Dev-User", devUser);
  } catch (_) { /* Authentication still works in production if browser storage is blocked. */ }

  let response;
  try {
    response = await fetch(normalizedPath, {
      method: options.method || "GET",
      headers,
      body: hasBody && typeof options.body !== "string" ? JSON.stringify(options.body) : options.body,
      credentials: "same-origin",
      cache: "no-store",
    });
  } catch (cause) {
    throw new ApiError("Unable to reach TNS Help Desk. Check your connection and try again.", {
      code: "network_error",
      details: cause,
    });
  }

  if (response.status === 204) return null;
  const contentType = response.headers.get("content-type") || "";
  let payload = null;
  if (contentType.includes("application/json")) {
    try { payload = await response.json(); } catch (_) {
      throw new ApiError("The server returned an invalid response. Try again later.", {
        status: response.status,
        code: "invalid_response",
      });
    }
  } else if (response.ok) {
    return null;
  }

  if (!response.ok) {
    const fallback = response.status >= 500
      ? "The service could not complete your request. Try again later."
      : "The request could not be completed.";
    throw new ApiError(apiMessage(payload, fallback), {
      status: response.status,
      code: response.status >= 500 ? "server_error" : "http_error",
      details: payload,
    });
  }
  return payload;
}

window.IssueDeskApi = Object.freeze({ api: requestApi, ApiError });

window.IssueDeskStorage = Object.freeze({
  get(key) { try { return window.localStorage.getItem(key) || ""; } catch (_) { return ""; } },
  set(key, value) { try { window.localStorage.setItem(key, value); return true; } catch (_) { return false; } },
  del(key) { try { window.localStorage.removeItem(key); return true; } catch (_) { return false; } },
  delete(key) { try { window.localStorage.removeItem(key); return true; } catch (_) { return false; } },
});
