"use strict";

const $ = (id) => document.getElementById(id);
const esc = (s) =>
  String(s == null ? "" : s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const store = window.IssueDeskStorage;
const { api } = window.IssueDeskApi;
const priorityPreview = window.PriorityPreview.create(api);
const selectedTicketIds = new Set();
let reassignIssueIds = [];

function applyTheme(theme) {
  const selected = ["light", "dark"].includes(theme) ? theme : "light";
  document.documentElement.dataset.theme = selected;
  store.set("theme", selected);
  const themeButton = $("theme-mode-button");
  if (themeButton) {
    themeButton.textContent = selected === "dark" ? "Enable light mode" : "Enable dark mode";
    themeButton.setAttribute("aria-label", selected === "dark" ? "Enable light mode" : "Enable dark mode");
  }
}
applyTheme(store.get("theme") || (matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light"));
$("theme-mode-button").addEventListener("click", () => {
  applyTheme(document.documentElement.dataset.theme === "dark" ? "light" : "dark");
});

const STATUS = { new: "New", in_progress: "In Progress", waiting: "Waiting for Requester", resolved: "Resolved", closed: "Closed" };
const PRI = { low: "Low", normal: "Normal", high: "High", critical: "Critical" };

const PAGE_SIZE = 50;

/* ---------- plumbing ---------- */

function toast(msg) {
  const t = document.createElement("div");
  t.className = "toast";
  t.textContent = msg;
  $("toasts").appendChild(t);
  setTimeout(() => t.remove(), 5000);
}

function showTicketStage(stage, issue) {
  const dialog = $("ticket-stage-dialog");
  const messages = {
    raised: ["TICKET SUBMITTED", "Your ticket is in the queue", issue.assigned_manager
      ? `We’ve recorded your request and routed it to ${issue.assigned_manager}.`
      : "We’ve recorded your request and placed it in the System Admin assignment queue."],
    accepted: ["TICKET ACCEPTED", "A Department Handler is on it", "Your ticket has been accepted and work is underway."],
    solved: ["TICKET SOLVED", "Your issue is marked resolved", "The Department Handler has marked your ticket as resolved. You can reopen it from your ticket list if you still need help."],
  };
  const [kicker, title, copy] = messages[stage];
  $("ticket-stage-kicker").textContent = kicker;
  $("ticket-stage-title").textContent = title;
  $("ticket-stage-copy").textContent = copy;
  $("ticket-stage-ref").textContent = issue.ref ? `Ticket ${issue.ref}` : "";
  if (typeof dialog.showModal === "function") {
    if (dialog.open) dialog.close();
    dialog.showModal();
  }
  else toast(`${title} · ${issue.ref || ""}`);
}

$("ticket-stage-close").addEventListener("click", () => $("ticket-stage-dialog").close());
$("ticket-stage-view").addEventListener("click", () => {
  $("ticket-stage-dialog").close();
  setTab("issues");
});

function ago(iso) {
  const s = Math.max(1, Math.round((Date.now() - new Date(iso).getTime()) / 1000));
  if (s < 60) return "just now";
  const m = Math.round(s / 60);
  if (m < 60) return m + " min ago";
  const h = Math.round(m / 60);
  if (h < 24) return h + " h ago";
  const d = Math.round(h / 24);
  if (d < 30) return d + " d ago";
  return new Date(iso).toLocaleDateString();
}

function slaCue(value) {
  return ({ "Within SLA": "On track", "At Risk": "At risk", "Breached": "Missed" })[value] || "On track";
}

function dateCue(value) {
  return value ? new Date(value).toLocaleString() : "Target pending";
}

function fatal(msg) {
  ["login", "setup", "main"].forEach((id) => ($(id).hidden = true));
  $("fatal").hidden = false;
  $("fatal-msg").textContent = msg;
}

/* ---------- start-up ---------- */

async function start() {
  try {
    const config = await api("/auth/config");
    window.IssueDeskState.aiEnabled = Boolean(config.ai_enabled);
    if (config.auth_mode === "easyauth") {
      const authResponse = await fetch("/.auth/me");
      if (!authResponse.ok) return showLogin();
      const identities = await authResponse.json();
      if (!Array.isArray(identities) || !identities.length) return showLogin();
    }
  } catch (e) {
    return fatal(e.message);
  }

  try {
    me = await api("/me");
  } catch (e) {
    if (e.status === 401 || e.status === 403 || e.status === undefined) return showLogin();
    return fatal(e.message);
  }
  renderWho();
  try {
    [departments, options] = await Promise.all([api("/departments"), api("/options")]);
  } catch (e) {
    return fatal(e.message);
  }
  if (
    ["employee", "supervisor"].includes(me.role) &&
    !departments.some((department) => department.id === me.department_id)
  ) return showSetup();
  const rolePage = { employee: "/employee", admin: "/admin", manager: "/manager", supervisor: "/supervisor", director: "/director" }[me.role];
  if (rolePage && location.pathname !== rolePage) {
    location.replace(rolePage);
    return;
  }
  startMain();
}

async function showLogin() {
  if (location.pathname !== "/login.html") location.replace("/login.html");
}

function renderWho() {
  $("who").hidden = false;
  $("who-name").textContent = me.name + (me.role !== "manager" && me.department ? " · " + me.department : "");
  $("who-avatar").textContent = me.name.trim().split(/\s+/).slice(0, 2).map((part) => part[0]).join("").toUpperCase();
  const role = $("who-role");
  role.textContent = { admin: "System Admin", employee: "Employee", manager: "Department Handler", supervisor: "Department Head", director: "Director" }[me.role] || me.role;
  role.classList.toggle("admin", me.role === "admin");
  $("profile-name").value = me.name || "";
  $("profile-employee-id").value = me.employee_id || "";
  $("profile-designation").value = me.designation || "";
  const employeeRole = ["employee", "supervisor", "director"].includes(me.role);
  $("profile-employee-id").required = employeeRole;
  $("profile-designation").required = employeeRole;
  $("profile-email").textContent = me.email || "";
  $("profile-role").textContent = role.textContent;
  $("profile-programme").textContent = me.role === "director" ? "Organization-wide" : (me.department || "Not assigned");
  if (!$("who-out")) {
    const a = document.createElement("button");
    a.id = "who-out";
    a.className = "btn";
    a.type = "button";
    a.textContent = "Sign out";
    a.addEventListener("click", async () => {
      a.disabled = true;
      try { await api("/auth/logout", { method: "POST" }); }
      finally { store.del("devUser"); location.href = "/login.html"; }
    });
    $("who").appendChild(a);
  }
}

function showSetup() {
  $("setup").hidden = false;
}
$("setup-refresh").addEventListener("click", () => {
  location.reload();
});

function startMain() {
  document.body.classList.add("signed-in");
  document.body.dataset.workspaceRole = me.role;
  $("setup").hidden = true;
  $("login").hidden = true;
  $("main").hidden = false;
  const admin = me.role === "admin";
  const canRaise = true;
  $("tab-overview").hidden = !admin;
  $("tab-reports").hidden = !["admin", "supervisor", "director"].includes(me.role);
  $("unassigned-filter").hidden = !(admin || ["supervisor", "director"].includes(me.role));
  $("tab-people").hidden = !admin;
  $("tab-raise").hidden = !canRaise;
  document.querySelector(".sidebar-callout").hidden = !canRaise;
  $("issues-description").textContent = {
    admin: "System administration and organization-wide ticket oversight.",
    manager: "Handle tickets assigned to you and tickets you raised.",
    supervisor: "Review your department tickets and reassign work to another available handler in your department.",
    director: "Track organization-wide tickets and reassign work to available department handlers.",
    employee: "Follow progress on the tickets you raised.",
  }[me.role];
  if (me.role !== "admin") $("q-status").value = "all";
  fillSelects();
  readQueueFiltersFromUrl();
  setTab(admin ? "overview" : me.role === "employee" ? "raise" : "issues");
  if (admin) loadUsers();
  else if (["supervisor", "director"].includes(me.role)) loadTicketAdmins();
  if (refreshTimer) clearInterval(refreshTimer);
  refreshTimer = setInterval(() => {
    if (!document.hidden && !autoRefreshPaused) refresh();
  }, 20000);
}

function fillSelects() {
  const admin = me.role === "admin";
  $("unassigned-filter").hidden = !(admin || ["supervisor", "director"].includes(me.role));
  const requesterRecord = $("requester-record");
  const employeeRoles = ["employee", "supervisor", "director"];
  const isEmployeeAccount = employeeRoles.includes(me.role);
  requesterRecord.hidden = !isEmployeeAccount;
  if (isEmployeeAccount) {
    $("requester-employee-id").textContent = me.employee_id || "Not set";
    $("requester-name").textContent = me.name || "Not set";
    $("requester-designation").textContent = me.designation || "Not set";
    $("requester-department").textContent = me.department || "Not assigned";
    $("requester-email").textContent = me.email || "Not set";
    const profileReady = Boolean(me.employee_id && me.designation);
    $("requester-profile-hint").textContent = profileReady
      ? "These profile details will be saved with your ticket."
      : "Your employee ID and designation need to be added by an administrator before you can submit a ticket.";
    $("submit").disabled = !profileReady;
  }
  $("f-dept").innerHTML = departments.map((d) =>
    `<option value="${d.id}" ${d.id === me.department_id ? "selected" : ""}>${esc(d.name)}</option>`
  ).join("");
  const profileDepartment = departments.find((department) => department.id === me.department_id);
  $("f-dept-readonly").hidden = !profileDepartment;
  $("f-dept").hidden = Boolean(profileDepartment);
  if (profileDepartment) $("f-dept-readonly").textContent = profileDepartment.name;
  $("f-dept").disabled = departments.length === 0;
  $("f-dept-hint").textContent = profileDepartment
    ? "Recorded from your approved profile. Contact a System Admin if this department needs correction."
    : "Choose the department for this request. Employee tickets always use the department on the approved profile.";
  $("q-department").innerHTML = `<option value="">All departments</option>` + departments
    .map((d) => `<option value="${d.id}">${esc(d.name)}</option>`).join("");
  $("q-category").innerHTML = `<option value="">All categories</option>` + options.categories
    .map((category) => `<option value="${esc(category)}">${esc(category)}</option>`).join("");
  $("report-department").innerHTML = `<option value="">All departments</option>` + departments.map((d) => `<option value="${d.id}">${esc(d.name)}</option>`).join("");
  $("report-category").innerHTML = `<option value="">All categories</option>` + options.categories.map((c) => `<option value="${esc(c)}">${esc(c)}</option>`).join("");
  $("f-cat").innerHTML = options.categories.map((c) => `<option>${esc(c)}</option>`).join("");
  $("department-list").innerHTML = departments.map((department) =>
    `<span class="program-chip">${esc(department.name)}</span>`
  ).join("");
  $("route-category").innerHTML = `<option value="*">Default — all categories</option>` +
    options.categories.map((category) => `<option value="${esc(category)}">${esc(category)}</option>`).join("");
  $("route-department").innerHTML = departments.map((department) =>
    `<option value="${department.id}">${esc(department.name)}</option>`
  ).join("");
}

/* ---------- tabs ---------- */

const helpArticles = [
  { title: "Sign-in and password help", tags: "login sign in password reset", body: "Sign in with your approved email and password. Use Forgot password on the login page to receive a one-time reset link by email. Access requests require administrator approval." },
  { title: "Raise a clear support ticket", tags: "create ticket incident request issue", body: "Choose the closest category, give the affected service or device, describe what you expected and what happened, and include when it started. Avoid passwords and sensitive personal data. Your employee details are attached from your profile." },
  { title: "Track a ticket and its status", tags: "status new progress waiting resolved closed lifecycle", body: "New means received. In progress means support is working on it. Waiting means support needs information or an external action. Resolved means a fix or answer was provided; closed tickets remain in your history." },
  { title: "Add information or an attachment", tags: "comment conversation file attachment pdf image", body: "Open the ticket conversation to add an update or attach a PDF, image, text, CSV, DOCX or XLSX file. Files are limited to 5 MB each and 10 per ticket. Never attach passwords or confidential files." },
  { title: "Request access to the help desk", tags: "access registration account approval", body: "Submit an access request from the login page. A system administrator reviews and approves accounts and assigns employee departments." },
  { title: "Escalate an urgent issue", tags: "urgent escalation critical priority deadline sla", body: "Describe the operational impact and how many people are affected. Support staff review priority and ownership. Deadline indicators are based on provisional calendar-hour targets and may change when service hours are approved." },
];

function renderHelpArticles() {
  const query = $("help-search").value.trim().toLocaleLowerCase();
  const matches = helpArticles.filter((article) => `${article.title} ${article.tags} ${article.body}`.toLocaleLowerCase().includes(query));
  $("help-articles").innerHTML = matches.length
    ? matches.map((article) => `<article class="help-article"><h3>${esc(article.title)}</h3><p>${esc(article.body)}</p></article>`).join("") + (me.role === "employee" || me.role === "admin" ? `<button class="btn primary" type="button" data-tab="raise">Still need help? Raise a ticket</button>` : "")
    : `<p class="hint">No matching article. Try a different search${me.role === "employee" || me.role === "admin" ? `, or <button class="text-link" type="button" data-tab="raise">raise a ticket</button>` : ""}.</p>`;
}

function setTab(name) {
  ["overview", "reports", "raise", "issues", "help", "people", "profile"].forEach((t) => {
    $("view-" + t).hidden = t !== name;
    const button = $("tab-" + t);
    if (t === name) button.setAttribute("aria-current", "page");
    else button.removeAttribute("aria-current");
  });
  const titles = {
    overview: ["Operations overview", "Ticket workload and service risk across the organization."],
    reports: ["Service reports", "Review ticket intake, resolution, workload and deadlines for a selected period."],
    raise: ["Raise a support ticket", "Tickets route to an available handler in the affected department; System Admins are notified."],
    issues: ["Ticket queue", {
      admin: "Manage system access and oversee organization-wide ticket operations.",
      manager: "Work tickets assigned to you and review tickets you raised.",
      supervisor: "Review your department tickets and reassign work to another available handler in your department.",
      director: "Track organization-wide tickets and reassign work to available department handlers.",
      employee: "Follow each ticket you raised through resolution.",
    }[me.role]],
    help: ["Help articles", "Search quick guidance and find the right next step."],
    people: ["System administration", "Manage departments, access, Department Handler capacity and category routing."],
    profile: ["My profile", "Update the employee details recorded with your tickets."],
  };
  $("page-title").textContent = titles[name][0];
  $("page-subtitle").textContent = titles[name][1];
  document.title = `${titles[name][0]} | TNS Help Desk`;
  if (name === "people") loadUsers();
  if (name === "issues") refresh();
  if (name === "overview") loadOverview();
  if (name === "reports") loadReports();
  if (name === "help") renderHelpArticles();
}
document.querySelectorAll("[data-tab]").forEach((b) => b.addEventListener("click", () => setTab(b.dataset.tab)));
$("sidebar-raise").addEventListener("click", () => {
  setTab("raise");
  const heading = $("request-form-heading");
  heading.focus({ preventScroll: true });
  heading.scrollIntoView({ behavior: "smooth", block: "start" });
});
$("help-search").addEventListener("input", renderHelpArticles);
$("help-articles").addEventListener("click", (event) => {
  if (event.target.closest('[data-tab="raise"]')) setTab("raise");
});
$("pause-refresh").addEventListener("click", () => {
  autoRefreshPaused = !autoRefreshPaused;
  $("pause-refresh").setAttribute("aria-pressed", String(autoRefreshPaused));
  $("pause-refresh").textContent = autoRefreshPaused ? "Resume updates" : "Pause updates";
  $("refresh-state").textContent = autoRefreshPaused ? "Automatic updates paused" : "Updates every 20 seconds";
});

$("profile-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const button = event.currentTarget.querySelector('button[type="submit"]');
  const error = $("profile-error");
  error.textContent = "";
  button.disabled = true;
  try {
    me = await api("/me/profile", { method: "PATCH", body: {
      name: $("profile-name").value.trim(),
      employee_id: $("profile-employee-id").value.trim(),
      designation: $("profile-designation").value.trim(),
    }});
    renderWho();
    fillSelects();
    toast("Profile saved.");
  } catch (requestError) { error.textContent = requestError.message; }
  finally { button.disabled = false; }
});

async function loadOverview() {
  const metrics = $("overview-metrics");
  metrics.innerHTML = `<div class="panel empty"><strong>Loading overview</strong><span>Updating service metrics.</span></div>`;
  try {
    const summary = await api("/summary");
    const [integration, notifications] = await Promise.all([
      api("/integrations/sheets/status").catch((error) => ({ error })),
      api("/integrations/notifications/status").catch((error) => ({ error })),
    ]);
    const statuses = summary.by_status || {};
    const open = (statuses.new || 0) + (statuses.in_progress || 0) + (statuses.waiting || 0);
    const cards = [
      ["Open tickets", open, "Active across the organization", "blue"],
      ["Critical", summary.critical_open || 0, "Open critical tickets", "red"],
      ["SLA at risk", summary.sla_at_risk || 0, "Approaching a response or resolution target", "amber"],
      ["Needs an owner", summary.unassigned_open || 0, "Tickets without an available Department Handler", "violet"],
    ];
    metrics.innerHTML = cards.map(([label, value, note, tone]) => `<article class="metric-card metric-${tone}"><span>${label}</span><strong>${value}</strong><small>${note}</small></article>`).join("");
    const slaCategories = Object.entries(summary.sla_by_category || {});
    $("category-sla-table").innerHTML = slaCategories.length
      ? `<thead><tr><th>Category</th><th>Tickets</th><th>Open</th><th>At risk</th><th>Breached</th><th>SLA met</th><th>Avg response (h)</th><th>Avg resolution (h)</th></tr></thead><tbody>${slaCategories.map(([category, row]) => `<tr><td>${esc(category)}</td><td>${row.tickets}</td><td>${row.open}</td><td>${row.at_risk}</td><td>${row.breached}</td><td>${row.resolved ? Math.round(row.within_sla / row.resolved * 100) + "%" : "—"}</td><td>${row.average_response_hours ?? "—"}</td><td>${row.average_resolution_hours ?? "—"}</td></tr>`).join("")}</tbody>`
      : `<caption>No ticket activity to report by category.</caption>`;
    const managers = summary.open_by_manager || [];
    const managerMax = Math.max(1, ...managers.map((row) => row.open));
    $("manager-workload").innerHTML = managers.length
      ? managers.map((row) => `<div class="workload-row"><div><strong>${esc(row.manager)}</strong><span>${row.open} open</span></div><div class="workload-track"><span style="width:${Math.round(row.open / managerMax * 100)}%"></span></div></div>`).join("")
      : `<p class="hint">No Department Handler workload to show.</p>`;
    const departmentRows = Object.entries(summary.by_department || {}).sort((a, b) => b[1] - a[1]);
    $("department-report").innerHTML = departmentRows.length
      ? departmentRows.map(([name, count]) => `<div class="report-bar-row"><span>${esc(name)}</span><span class="report-bar-track"><span style="width:${summary.total ? Math.max(2, count / summary.total * 100) : 0}%"></span></span><strong>${count}</strong></div>`).join("")
      : `<p class="hint">No ticket records to report by department.</p>`;
    const priorityOrder = { critical: 0, high: 1, normal: 2, low: 3 };
    const priorityRows = Object.entries(summary.by_priority || {}).sort((a, b) => (priorityOrder[a[0]] ?? 4) - (priorityOrder[b[0]] ?? 4));
    $("priority-report").innerHTML = priorityRows.length
      ? priorityRows.map(([name, count]) => `<div class="report-bar-row"><span>${esc(PRI[name] || name)}</span><span class="report-bar-track"><span style="width:${summary.total ? Math.max(2, count / summary.total * 100) : 0}%"></span></span><strong>${count}</strong></div>`).join("")
      : `<p class="hint">No ticket records to report by priority.</p>`;
    $("overview-risk").innerHTML = `<button class="risk-row" type="button" data-open-filter="unassigned"><span class="risk-dot risk-red"></span><span><strong>${summary.unassigned_open || 0} without an owner</strong><small>Assign an available Department Handler to resolve these tickets.</small></span><span aria-hidden="true">›</span></button>
      <div class="risk-row risk-row-static"><span class="risk-dot risk-amber"></span><span><strong>${summary.sla_at_risk || 0} approaching SLA</strong><small>${summary.sla_breached || 0} currently breached under provisional targets.</small></span><span class="field-hint">Provisional targets</span></div>
      <div class="overview-footnote">SLA indicators use the current provisional hour targets. Service hours and pause rules still need owner approval.</div>`;
    if (integration.error) {
      $("integration-status").textContent = `Unable to load status: ${integration.error.message}`;
      $("integration-retry").hidden = true;
    } else if (!integration.enabled) {
      $("integration-status").textContent = "Google Sheets reporting is optional and is not configured.";
      $("integration-retry").hidden = true;
    } else {
      const counts = integration.counts || {};
      $("integration-status").innerHTML = `<strong class="integration-good">Sheets sync enabled</strong><span>${counts.pending || 0} pending · ${counts.processing || 0} processing · ${counts.needs_attention || 0} need attention</span>`;
      $("integration-retry").hidden = !(counts.needs_attention > 0);
    }
    if (notifications.error) {
      $("notification-status").textContent = `Unable to load status: ${notifications.error.message}`;
      $("notification-retry").hidden = true;
    } else {
      const counts = notifications.counts || {};
      $("notification-status").innerHTML = `<strong class="integration-good">${notifications.configured ? "Configured" : "Email/Chat not configured"}</strong><span>${counts.pending || 0} pending · ${counts.processing || 0} processing · ${counts.needs_attention || 0} need attention</span>`;
      $("notification-retry").hidden = !(counts.needs_attention > 0);
    }
  } catch (error) {
    if (error.status === 401) { location.reload(); return; }
    metrics.innerHTML = `<div class="panel empty"><strong>Overview unavailable</strong><span>${esc(error.message)}</span><button class="btn" type="button" id="overview-retry">Try again</button></div>`;
  }
}

$("overview-refresh").addEventListener("click", loadOverview);
$("overview-metrics").addEventListener("click", (event) => {
  if (event.target.closest("#overview-retry")) loadOverview();
});
$("overview-risk").addEventListener("click", (event) => {
  const action = event.target.closest("[data-open-filter]");
  if (!action) return;
  $("q-status").value = action.dataset.openFilter;
  setTab("issues");
});
$("integration-retry").addEventListener("click", async () => {
  const button = $("integration-retry");
  button.disabled = true;
  try {
    const result = await api("/integrations/sheets/retry", { method: "POST" });
    toast(`${result.requeued} reporting jobs queued for retry.`);
    await loadOverview();
  } catch (error) {
    toast(error.message);
  } finally {
    button.disabled = false;
  }
});
$("notification-retry").addEventListener("click", async () => {
  const button = $("notification-retry");
  button.disabled = true;
  try {
    const result = await api("/integrations/notifications/retry", { method: "POST" });
    toast(`${result.requeued} notification jobs queued for retry.`);
    await loadOverview();
  } catch (error) {
    toast(error.message);
  } finally {
    button.disabled = false;
  }
});

/* ---------- loading and change detection ---------- */

function readQueueFiltersFromUrl() {
  const params = new URLSearchParams(location.search);
  if (["open", "all", "unassigned", ...Object.keys(STATUS)].includes(params.get("status"))) $("q-status").value = params.get("status");
  if (["unassigned", "unavailable"].includes(params.get("owner_state"))) $("q-owner-state").value = params.get("owner_state");
  if (["on_track", "at_risk", "missed"].includes(params.get("sla_state"))) $("q-sla").value = params.get("sla_state");
  for (const [key, id] of [["q", "q-text"], ["date_from", "q-date-from"], ["date_to", "q-date-to"], ["department_id", "q-department"], ["category", "q-category"], ["priority", "q-priority"]]) {
    const value = params.get(key);
    if (value) $(id).value = value;
  }
  const ownerId = params.get("assigned_manager_id");
  if (ownerId) $("q-owner").dataset.pendingValue = ownerId;
}

function saveQueueFiltersToUrl(params) {
  const url = new URL(location.href);
  url.search = params.toString();
  window.history.replaceState(null, "", url.pathname + url.search + url.hash);
}

async function refresh() {
  try {
    if (me.role === "manager") refreshAssignmentNotice();
    const params = new URLSearchParams({
      status: $("q-status").value,
      page: String(issuePage),
      page_size: String(PAGE_SIZE),
    });
    const search = $("q-text").value.trim();
    if (search) params.set("q", search);
    if ($("q-date-from").value) params.set("date_from", $("q-date-from").value);
    if ($("q-date-to").value) params.set("date_to", $("q-date-to").value);
    if ($("q-department").value) params.set("department_id", $("q-department").value);
    if ($("q-owner").value) params.set("assigned_manager_id", $("q-owner").value);
    else if ($("q-owner").dataset.pendingValue) params.set("assigned_manager_id", $("q-owner").dataset.pendingValue);
    if ($("q-category").value) params.set("category", $("q-category").value);
    if ($("q-priority").value) params.set("priority", $("q-priority").value);
    if ($("q-owner-state").value) params.set("owner_state", $("q-owner-state").value);
    if ($("q-sla").value) params.set("sla_state", $("q-sla").value);
    saveQueueFiltersToUrl(params);
    const result = await api("/issues?" + params.toString());
    const lastPage = Math.max(1, Math.ceil(result.total / PAGE_SIZE));
    if (issuePage > lastPage) {
      issuePage = lastPage;
      return refresh();
    }
    const list = result.items;
    issueTotal = result.total;
    queueNewCount = result.new_count || 0;
    detectChanges(list);
    issues = list;
    hasLoadedIssues = true;
    refreshErrorShown = false;
    $("list").setAttribute("aria-busy", "false");
    renderPagination();
    render();
  } catch (e) {
    if (e.status === 401) location.reload();
    else {
      hasLoadedIssues = true;
      $("list").setAttribute("aria-busy", "false");
      $("list").innerHTML = `<div class="panel empty"><strong>Unable to load requests</strong><span>Check your connection and try again.</span><button class="btn" type="button" data-action="retry">Try again</button></div>`;
      if (!refreshErrorShown) toast(e.message);
      refreshErrorShown = true;
    }
  }
}

async function refreshAssignmentNotice() {
  try {
    const notices = await api("/notifications");
    const newest = notices.find((notice) => !notice.read);
    const banner = $("assignment-notice");
    banner.hidden = !newest;
    if (!newest) return;
    banner.dataset.noticeId = newest.id;
    banner.dataset.issueId = newest.issue_id;
    $("assignment-notice-text").textContent = newest.message;
  } catch (_) { /* ticket queue remains usable if the notice request fails */ }
}
$("assignment-notice-open").addEventListener("click", async () => {
  const banner = $("assignment-notice");
  try { await api(`/notifications/${banner.dataset.noticeId}/read`, {method:"POST"}); } catch (_) {}
  banner.hidden = true;
  setTab("issues");
  const issue = Number(banner.dataset.issueId);
  if (issue) openTicket(issue);
});

async function openTicket(id) {
  issueViewMode = "cards";
  open.add(id);
  setTab("issues");
  render();
  try {
    const detail = await api(`/issues/${id}`);
    history[id] = detail.history;
    commentsByIssue[id] = detail.comments;
    attachmentsByIssue[id] = detail.attachments || [];
    commentsOpen.add(id);
    render();
  } catch (error) { toast(error.message); }
}

function renderTicketTable() {
  const table = $("ticket-table");
  if (!issues.length) {
    table.innerHTML = `<caption>No tickets match these filters. Adjust the date or status filters, or switch to card view.</caption>`;
    return;
  }
  const canReassign = ["admin", "supervisor", "director"].includes(me.role);
  $("bulk-reassign").hidden = !canReassign;
  $("selected-ticket-count").textContent = `${selectedTicketIds.size} selected`;
  table.innerHTML = `<thead><tr>${canReassign ? "<th>Select</th>" : ""}<th>Ticket</th><th>Summary</th><th>Type</th><th>Status</th><th>Priority</th><th>Problem category</th><th>Department</th><th>Requester</th><th>Department Handler</th><th>Created</th><th></th></tr></thead><tbody>${issues.map((issue) => `<tr>
    ${canReassign ? `<td><input type="checkbox" aria-label="Select ticket ${esc(issue.ref)} for reassignment" data-select-ticket="${issue.id}" ${selectedTicketIds.has(issue.id) ? "checked" : ""}></td>` : ""}<td>${esc(issue.ref)}</td><td>${esc(issue.title)}</td><td>${issue.ticket_type === "service_request" ? "Service request" : "Incident"}</td><td>${esc(STATUS[issue.status])}</td>
    <td>${esc(PRI[issue.priority])}</td><td>${esc(issue.category)}</td><td>${esc(issue.department)}</td>
    <td>${esc(issue.employee_name || issue.raised_by)}</td><td>${esc(issue.assignee || issue.assigned_manager || "Unassigned")}</td>
    <td>${new Date(issue.created_at).toLocaleDateString()}</td><td><button class="text-link" type="button" data-open-ticket="${issue.id}">Open</button></td>
  </tr>`).join("")}</tbody>`;
}

function updateTicketView() {
  const tableMode = issueViewMode === "table";
  $("list").hidden = tableMode;
  $("ticket-table-wrap").hidden = !tableMode;
  const button = $("toggle-ticket-view");
  button.textContent = tableMode ? "Card view" : "Table view";
  button.setAttribute("aria-pressed", String(tableMode));
  if (tableMode) renderTicketTable();
}

function exportParams() {
  const params = new URLSearchParams({ status: $("q-status").value, page_size: "100" });
  const search = $("q-text").value.trim();
  if (search) params.set("q", search);
  if ($("q-date-from").value) params.set("date_from", $("q-date-from").value);
  if ($("q-date-to").value) params.set("date_to", $("q-date-to").value);
  if ($("q-department").value) params.set("department_id", $("q-department").value);
  if ($("q-owner").value) params.set("assigned_manager_id", $("q-owner").value);
  if ($("q-category").value) params.set("category", $("q-category").value);
  if ($("q-priority").value) params.set("priority", $("q-priority").value);
  if ($("q-owner-state").value) params.set("owner_state", $("q-owner-state").value);
  if ($("q-sla").value) params.set("sla_state", $("q-sla").value);
  return params;
}

async function fetchAllFilteredIssues() {
  const base = exportParams();
  let page = 1, total = Infinity;
  const rows = [];
  while (rows.length < total) {
    const params = new URLSearchParams(base);
    params.set("page", String(page++));
    const result = await api("/issues?" + params.toString());
    total = result.total;
    rows.push(...result.items);
    if (page > 101) throw new Error("Export is limited to 10,000 tickets. Narrow the date or status filters.");
  }
  return rows;
}

const exportColumns = [
  ["Ticket", "ref"], ["Title", "title"], ["Description", "description"], ["Type", "ticket_type"],
  ["Status", "status"], ["Priority", "priority"], ["Category", "category"],
  ["Department", "department"], ["Employee", "employee_name"],
  ["Employee ID", "employee_id"], ["Designation", "designation"],
  ["Employee email", "employee_email"], ["Department Handler", "assigned_manager"],
  ["Assignee", "assignee"], ["Created at", "created_at"],
];

function csvCell(value) {
  let text = String(value ?? "");
  if (/^\s*[=+@-]/.test(text)) text = "'" + text;
  return `"${text.replace(/"/g, '""')}"`;
}

async function exportTickets(format) {
  const printWindow = format === "print" ? window.open("", "_blank") : null;
  if (format === "print" && !printWindow) { toast("Allow pop-ups to print or save this export as PDF."); return; }
  if (printWindow) printWindow.opener = null;
  try {
    const rows = await fetchAllFilteredIssues();
    if (!rows.length) { if (printWindow) printWindow.close(); toast("There are no tickets matching these filters to export."); return; }
    const values = [exportColumns.map(([label]) => label), ...rows.map((row) => exportColumns.map(([, key]) => row[key]))];
    if (format === "csv") {
      const blob = new Blob(["\uFEFF" + values.map((line) => line.map(csvCell).join(",")).join("\r\n")], { type: "text/csv;charset=utf-8" });
      const link = document.createElement("a");
      link.href = URL.createObjectURL(blob);
      link.download = `tns-help-desk-${new Date().toISOString().slice(0, 10)}.csv`;
      link.click();
      URL.revokeObjectURL(link.href);
      return;
    }
    const table = `<table><thead><tr>${values[0].map((value) => `<th>${esc(value)}</th>`).join("")}</tr></thead><tbody>${values.slice(1).map((line) => `<tr>${line.map((value) => `<td>${esc(value)}</td>`).join("")}</tr>`).join("")}</tbody></table>`;
    printWindow.document.write(`<!doctype html><html><head><meta charset="utf-8"><title>TNS Help Desk ticket export</title><style>body{font:12px Arial,sans-serif;color:#172331}h1{font-size:20px}p{color:#4b5968}table{border-collapse:collapse;width:100%}th,td{border:1px solid #9aa6b2;padding:6px;text-align:left;vertical-align:top;overflow-wrap:anywhere}th{background:#edf2f7}tr{break-inside:avoid}@media print{@page{size:landscape;margin:12mm}body{font-size:9px}h1{font-size:16px}}</style></head><body><h1>TNS Help Desk ticket export</h1><p>${rows.length} tickets · generated ${new Date().toLocaleString()}</p>${table}</body></html>`);
    printWindow.document.close();
    setTimeout(() => { printWindow.focus(); printWindow.print(); }, 250);
  } catch (error) { if (printWindow) printWindow.close(); toast(error.message); }
}

function renderPagination() {
  const pageCount = Math.ceil(issueTotal / PAGE_SIZE);
  $("issue-pagination").hidden = pageCount <= 1;
  $("page-prev").disabled = issuePage <= 1;
  $("page-next").disabled = issuePage >= pageCount;
  const firstItem = issueTotal ? (issuePage - 1) * PAGE_SIZE + 1 : 0;
  const lastItem = Math.min(issuePage * PAGE_SIZE, issueTotal);
  $("page-summary").textContent = `${firstItem}–${lastItem} of ${issueTotal} tickets`;
}

function detectChanges(list) {
  if (!firstLoad) {
    list.forEach((i) => {
      const prev = seen.get(i.id);
      if (["admin", "manager", "supervisor"].includes(me.role)) {
        if (prev === undefined && i.status === "new") toast(`New issue from ${i.department}: ${i.title}`);
      } else if (prev !== undefined && prev !== i.status) {
        if (me.role === "employee" && i.status === "in_progress") showTicketStage("accepted", i);
        else if (me.role === "employee" && i.status === "resolved") showTicketStage("solved", i);
        else toast(`${i.ref} is now ${STATUS[i.status]}`);
      }
    });
  }
  list.forEach((i) => seen.set(i.id, i.status));
  firstLoad = false;
}

/* ---------- issue log ---------- */

function cardHTML(i) {
  const canManage = me.role === "admin" || (me.role === "manager" && i.assigned_manager_id === me.id);
  const canAssign = ["admin", "supervisor", "director"].includes(me.role);
  const canComment = me.role === "admin" || canManage || i.raised_by_email === me.email;
  const canSeeEmployeeRecord = ["employee", "manager", "supervisor", "director", "admin"].includes(me.role);
  let h = `<article class="card ${i.status === "new" ? "is-new" : ""} ${!i.assigned_manager ? "is-exception" : ""}" data-id="${i.id}">
    <div class="top">${canAssign ? `<label class="ticket-select"><input type="checkbox" aria-label="Select ticket ${esc(i.ref)} for reassignment" data-select-ticket="${i.id}" ${selectedTicketIds.has(i.id) ? "checked" : ""}><span>Select</span></label>` : ""}<span class="id">Ticket ${esc(i.ref)}</span><span class="pill s-${i.status}">${STATUS[i.status]}</span>
    <span class="pill p-${i.priority}">${PRI[i.priority]}</span><span class="pill dept">${esc(i.department)}</span>
    <span class="pill dept">${i.ticket_type === "service_request" ? "Service request" : "Incident"}</span><span class="pill dept">${esc(i.category)}</span>${!i.assigned_manager ? `<span class="pill routing-exception">Needs an owner</span>` : ""}</div>
    <h3>${esc(i.title)}</h3><p>${esc(i.description)}</p>
    <div class="meta">Raised by ${esc(i.employee_name || i.raised_by)} · ${ago(i.created_at)} · Department Handler: ${esc(i.assigned_manager || "Unassigned")}${i.assignee ? " · Assigned to " + esc(i.assignee) : ""}</div>`;
  if (canSeeEmployeeRecord) h += `<div class="requester-detail"><span><b>Employee name</b> ${esc(i.employee_name || i.raised_by || "Not provided")}</span><span><b>Employee ID</b> ${esc(i.employee_id || "Not provided")}</span><span><b>Designation</b> ${esc(i.designation || "Not provided")}</span><span><b>Email</b> ${esc(i.employee_email || i.raised_by_email)}</span></div>`;
  if (i.routing_reason && me.role !== "employee") h += `<p class="field-hint routing-reason">Chosen because: ${esc(i.routing_reason)} <span>(simulated assignment explanation in this workspace)</span></p>`;
  if (!i.assigned_manager) h += `<p class="routing-exception-message">No eligible Department Handler is available yet. A System Admin will assign this ticket.</p>`;
  if (canAssign) h += `<div class="actions"><button class="btn" type="button" data-reassign="${i.id}">Reassign to available Department Handler</button></div>`;
  if (i.admin_note) h += `<div class="note"><b>Admin update:</b> ${esc(i.admin_note)}</div>`;
  if (!["resolved", "closed"].includes(i.status) && i.resolution_target_hours) {
    const deadlineTone = i.sla_status === "Breached" ? "sla-breached" : i.sla_status === "At Risk" ? "sla-at-risk" : "sla-on-track";
    h += `<section class="sla-deadline ${deadlineTone}" aria-label="Provisional response and resolution deadlines"><strong>Provisional, pending service owner approval</strong><span>Response due: ${esc(dateCue(i.response_due_at))} · ${esc(slaCue(i.response_sla_status))}</span><span>Resolution due: ${esc(dateCue(i.resolution_due_at))} · ${esc(slaCue(i.resolution_sla_status))}</span></section>`;
  }
  h += `<p class="field-hint">Priority assessment: ${esc(i.priority_reason || "Not available")}${i.priority_reported && i.priority_reported !== i.priority ? ` · Reported as ${esc(PRI[i.priority_reported] || i.priority_reported)}` : ""}${i.priority_override_reason ? ` · Department Handler override: ${esc(i.priority_override_reason)}` : ""}</p>`;
  if (i.status === "resolved" && i.auto_close_at) h += `<p class="field-hint">Scheduled to close ${new Date(i.auto_close_at).toLocaleString()} unless reopened.</p>`;
  h += `<div class="actions"><button class="btn" type="button" data-comment-act="toggle">${commentsOpen.has(i.id) ? "Hide comments" : "Comments"}</button></div>`;
  if (commentsOpen.has(i.id)) {
    h += `<section class="comment-thread" aria-label="Ticket comments">
      <h4>Ticket conversation</h4>
      ${window.TicketConversation.comments(i.id)}
      ${attachmentsByIssue[i.id] ? `<div class="attachment-list"><strong>Attachments</strong>${attachmentsByIssue[i.id].length ? attachmentsByIssue[i.id].map((file) => `<button class="text-link attachment-link" type="button" data-download-attachment="${file.id}">${esc(file.filename)} <span class="field-hint">(${(file.size_bytes / 1024).toFixed(0)} KB)</span></button>`).join("") : `<span class="field-hint">No files attached.</span>`}</div>` : ""}
      ${commentsLoading.has(i.id) || !commentsByIssue[i.id] ? "" : canComment ? `<form class="comment-form" data-comment-form="${i.id}">
        <label for="comment-${i.id}">Add a comment</label>
        <textarea id="comment-${i.id}" name="body" maxlength="2000" required placeholder="Share an update or ask a question"></textarea>
        ${me.role === "admin" || (me.role === "manager" && i.assigned_manager_id === me.id) ? `<label class="internal-note-toggle"><input type="checkbox" name="is_internal"> Internal note (support team only)</label>` : ""}
        <div class="comment-actions"><button class="btn primary" type="submit">Post comment</button><input id="attachment-file-${i.id}" type="file" accept=".pdf,.png,.jpg,.jpeg,.txt,.csv,.docx,.xlsx"><button class="btn" type="button" data-upload-attachment="${i.id}">Upload file</button>${me.role === "admin" || (me.role === "manager" && i.assigned_manager_id === me.id) ? `<button class="btn" type="button" data-ai-draft="${i.id}" ${window.IssueDeskState.aiEnabled ? "" : "disabled title=\"Configure AI_API_URL, AI_MODEL and AI_API_KEY to enable\""}>AI reply draft</button>` : ""}</div>
        ${(me.role === "admin" || (me.role === "manager" && i.assigned_manager_id === me.id)) && !window.IssueDeskState.aiEnabled ? `<span class="field-hint">AI drafts are off until an AI service is configured.</span>` : ""}
      </form>` : `<p class="field-hint">Read-only tracking: only the assigned Department Handler or system administrator can respond or add files.</p>`}
    </section>`;
  }
  if (canManage) {
    h += `<div class="actions">`;
    if (i.status === "new") h += `<button class="btn primary" data-act="start">Start work</button>`;
    if (i.status !== "resolved" && i.status !== "closed") h += `<button class="btn" data-act="resolve">Mark resolved</button>`;
    else h += `<button class="btn" data-act="reopen">Reopen</button>`;
    h += `<button class="btn" data-act="toggle">${open.has(i.id) ? "Hide details" : "Triage details"}</button></div>`;
    if (open.has(i.id)) {
      const statusOptions = me.role === "admin" || i.status === "closed"
        ? STATUS
        : Object.fromEntries(Object.entries(STATUS).filter(([key]) => key !== "closed"));
      const opt = (map, cur) => Object.entries(map).map(([k, v]) => `<option value="${k}" ${k === cur ? "selected" : ""}>${v}</option>`).join("");
      h += `<div class="triage">
        <div class="field"><label for="st-${i.id}">Status</label><select id="st-${i.id}">${opt(statusOptions, i.status)}</select></div>
        <div class="field"><label for="pr-${i.id}">Priority</label><select id="pr-${i.id}">${opt(PRI, i.priority)}</select></div>
        ${me.role === "admin" ? `<div class="field full"><label for="manager-${i.id}">Department handler</label><select id="manager-${i.id}"><option value="">Choose an available department handler</option>${users.filter((u) => u.role === "manager" && u.department_id === i.department_id && u.is_active && u.manager_available).map((u) => `<option value="${u.id}" ${u.id === i.assigned_manager_id ? "selected" : ""}>${esc(u.name)} · ${esc(u.department || "No department")}</option>`).join("")}</select><span class="field-hint">Choose an available handler from this ticket's department.</span></div>` : ""}
        <div class="field full"><label for="override-${i.id}">Priority override reason</label><textarea id="override-${i.id}" maxlength="500" placeholder="Required only when changing the assessed priority">${esc(i.priority_override_reason || "")}</textarea></div>
        <div class="field"><label for="as-${i.id}">Assigned to</label><input id="as-${i.id}" maxlength="120" value="${esc(i.assignee)}"></div>
        <div class="field full"><label for="nt-${i.id}">Update for the employee</label><textarea id="nt-${i.id}" maxlength="1000" style="min-height:70px">${esc(i.admin_note)}</textarea></div>
        <div class="full"><button class="btn primary" data-act="save">Save changes</button></div>
        <div class="full"><label>History</label>${window.TicketConversation.history(i)}</div></div>`;
    }
  }
  return h + `</article>`;
}

function render() {
  const a = document.activeElement;
  if ($("list").contains(a) && (a.tagName === "TEXTAREA" || a.tagName === "INPUT")) { pending = true; return; }
  pending = false;
  const fresh = queueNewCount;
  $("newbadge").hidden = !["admin", "manager", "supervisor", "director"].includes(me.role) || !fresh;
  $("newbadge").textContent = fresh;
  if (!hasLoadedIssues) {
    $("list").innerHTML = `<div class="panel empty"><strong>Loading requests</strong><span>Your latest request activity will appear here.</span></div>`;
    updateTicketView();
    return;
  }
  if (!issues.length) {
    const filtered = Boolean($("q-text").value.trim()) || !["open", "all"].includes($("q-status").value);
    if (filtered) {
      const noResultsMessage = $("q-status").value === "unassigned"
        ? "Every open ticket has an assigned Department Handler."
        : "Try another search or adjust the status filter.";
      $("list").innerHTML = `<div class="panel empty"><strong>No tickets match these filters</strong><span>${noResultsMessage}</span><button class="btn" type="button" data-action="clear-filters">Clear filters</button></div>`;
      updateTicketView();
      return;
    }
    const emptyLabel = ["employee", "admin", "manager", "supervisor", "director"].includes(me.role)
      ? `<button class="btn" type="button" data-tab="raise">Raise a ticket</button>`
      : "";
    const emptyMessage = me.role === "director"
      ? "Tickets across the organization will appear here as employees submit issues."
      : me.role === "manager"
        ? "Tickets from every department, including resolved history, will appear here."
        : me.role === "admin" && $("q-status").value === "unassigned"
          ? "All open tickets currently have an assigned Department Handler."
          : "Tickets will appear here as employees raise requests.";
    $("list").innerHTML = `<div class="panel empty"><strong>No tickets in this view</strong><span>${emptyMessage}</span>${emptyLabel}</div>`;
    updateTicketView();
    return;
  }
  $("list").innerHTML = issues.length ? issues.map(cardHTML).join("")
    : `<div class="panel empty"><strong>No tickets match these filters</strong><span>Change the status or search terms to find other tickets.</span><button class="btn" type="button" data-action="clear-filters">Clear filters</button></div>`;
  updateTicketView();
}
$("toggle-ticket-view").addEventListener("click", () => {
  issueViewMode = issueViewMode === "cards" ? "table" : "cards";
  updateTicketView();
});
$("ticket-table").addEventListener("click", async (event) => {
  const button = event.target.closest("[data-open-ticket]");
  if (!button) return;
  await openTicket(Number(button.dataset.openTicket));
});
$("list").addEventListener("focusout", () => setTimeout(() => { if (pending) render(); }, 0));
$("q-status").addEventListener("change", () => { issuePage = 1; refresh(); });
$("q-date-from").addEventListener("change", () => { issuePage = 1; refresh(); });
$("q-date-to").addEventListener("change", () => { issuePage = 1; refresh(); });
$("q-department").addEventListener("change", () => { issuePage = 1; refresh(); });
for (const id of ["q-category", "q-priority", "q-owner", "q-owner-state", "q-sla"]) $(id).addEventListener("change", () => { issuePage = 1; refresh(); });
$("export-csv").addEventListener("click", () => exportTickets("csv"));
$("export-print").addEventListener("click", () => exportTickets("print"));
function reportParams() {
  const params = new URLSearchParams({period: $("report-period").value, status: $("report-status").value});
  for (const [key, id] of [["start_date", "report-start"], ["end_date", "report-end"], ["department_id", "report-department"], ["assigned_manager_id", "report-owner"], ["category", "report-category"], ["priority", "report-priority"], ["owner_state", "report-owner-state"], ["sla_state", "report-sla"], ["q", "report-search"]]) if ($(id).value) params.set(key, $(id).value);
  return params;
}
function reportTable(id, headers, rows) {
  $(id).innerHTML = rows.length ? `<thead><tr>${headers.map((h) => `<th>${esc(h)}</th>`).join("")}</tr></thead><tbody>${rows.map((row) => `<tr>${row.map((cell) => `<td>${esc(cell ?? "—")}</td>`).join("")}</tr>`).join("")}</tbody>` : `<caption>No records for this selection.</caption>`;
}
let currentReport = null;
async function loadReports() {
  const error = $("reports-error"); error.textContent = "";
  $("reports-content").setAttribute("aria-busy", "true");
  try {
    const params = reportParams();
    currentReport = await api("/reports?" + params.toString());
    const r = currentReport;
    $("report-metrics").innerHTML = [["Tickets raised", r.total_raised], ["Tickets resolved", r.total_resolved], ["Unassigned open", r.unassigned_open], ["SLA missed", r.deadline_performance.missed]].map(([label, value]) => `<article class="metric-card"><span>${label}</span><strong>${value}</strong><small>${esc(r.start_date)} to ${esc(r.end_date)}</small></article>`).join("");
    const days = [...new Set([...r.raised_by_day, ...r.resolved_by_day].map((x) => x.date))].sort();
    reportTable("report-raised-table", ["Date", "Raised", "Resolved"], days.map((day) => [day, r.raised_by_day.find((x) => x.date === day)?.count || 0, r.resolved_by_day.find((x) => x.date === day)?.count || 0]));
    const maxDay = Math.max(1, ...days.flatMap((day) => [r.raised_by_day.find((x) => x.date === day)?.count || 0, r.resolved_by_day.find((x) => x.date === day)?.count || 0]));
    $("report-raised-chart").innerHTML = days.length ? `<div class="report-chart-legend"><span>Raised</span><span>Resolved</span></div><div class="report-chart-columns">${days.map((day) => { const raised = r.raised_by_day.find((x) => x.date === day)?.count || 0; const resolved = r.resolved_by_day.find((x) => x.date === day)?.count || 0; return `<div class="report-chart-day" aria-label="${day}: ${raised} raised, ${resolved} resolved"><div class="report-chart-bars"><span class="report-chart-raised" style="height:${Math.max(2, raised / maxDay * 100)}%"></span><span class="report-chart-resolved" style="height:${Math.max(2, resolved / maxDay * 100)}%"></span></div><small>${esc(day.slice(5))}</small></div>`; }).join("")}</div>` : `<p class="field-hint">No ticket activity for these dates.</p>`;
    for (const [id, list] of [["report-department-table", r.raised_by_department], ["report-category-table", r.raised_by_category], ["report-priority-table", r.raised_by_priority], ["report-type-table", r.raised_by_type]]) reportTable(id, ["Group", "Count"], list.map((x) => [x.name, x.count]));
    reportTable("report-resolved-table", ["Department Handler", "Resolved", "Currently open", "Avg resolution hours", "On time", "Missed"], r.resolved_by_ticket_admin.map((x) => [x.ticket_admin, x.resolved, x.currently_open, x.average_resolution_hours, x.on_time, x.missed]));
    $("report-resolved-total").textContent = `${r.total_resolved} tickets were resolved in the selected period; averages and SLA compliance use these resolution records.`;
    $("report-unassigned").textContent = `${r.unassigned_open} open tickets have no assigned Department Handler.`;
    reportTable("report-workload-table", ["Department Handler", "Open", "Capacity", "Category skills"], r.workload_by_ticket_admin.map((x) => [x.ticket_admin, x.open, x.capacity, x.category_skills.join(", ")]));
    reportTable("report-reassignment-table", ["Ticket", "Actor", "From", "To", "Reason", "Time"], r.reassignments.map((x) => [x.ticket_code, x.actor, x.from, x.to, x.reason, x.at]));
    reportTable("report-deadlines-table", ["State", "Count"], [["On track", r.deadline_performance.on_track], ["At risk", r.deadline_performance.at_risk], ["Missed", r.deadline_performance.missed]]);
    const integrationPanel = $("integration-report-panel");
    integrationPanel.hidden = me.role !== "admin";
    if (me.role === "admin") reportTable("report-integrations-table", ["Provider", "Status", "Count"], Object.entries(r.integration_status || {}).flatMap(([provider, values]) => Object.entries(values).map(([status, count]) => [provider, status, count])));
    $("reports-content").setAttribute("aria-busy", "false");
  } catch (e) { error.textContent = e.message; $("reports-content").setAttribute("aria-busy", "false"); }
}
$("reports-apply").addEventListener("click", loadReports);
$("report-period").addEventListener("change", () => { const custom = $("report-period").value === "custom"; $("report-start-wrap").hidden = !custom; $("report-end-wrap").hidden = !custom; });
$("reports-xlsx").addEventListener("click", () => { location.href = "/reports/export.xlsx?" + reportParams().toString(); });
document.querySelectorAll("[data-report-csv]").forEach((button) => button.addEventListener("click", () => { location.href = `/reports/export.csv?${reportParams().toString()}&report=${encodeURIComponent(button.dataset.reportCsv)}`; }));
document.querySelectorAll("[data-print-report]").forEach((button) => button.addEventListener("click", () => {
  const panel = document.querySelector(`[data-report-panel="${button.dataset.printReport}"]`);
  if (!panel) return;
  const popup = window.open("", "_blank");
  if (!popup) { toast("Allow pop-ups to print or save this report as PDF."); return; }
  popup.opener = null;
  popup.document.write(`<!doctype html><html><head><meta charset="utf-8"><title>TNS Help Desk ${esc(button.dataset.printReport)} report</title><link rel="stylesheet" href="/css/styles.css"><style>body{padding:24px}.report-panel-head button{display:none!important}table{width:100%;border-collapse:collapse}th,td{border:1px solid #bbb;padding:6px;text-align:left}@media print{@page{size:landscape;margin:12mm}}</style></head><body><h1>TNS Help Desk report</h1><p>${esc(currentReport?.start_date || "")} to ${esc(currentReport?.end_date || "")} · Asia/Calcutta</p>${panel.outerHTML}</body></html>`);
  popup.document.close(); popup.focus(); setTimeout(() => popup.print(), 250);
}));
$("list").addEventListener("change", (event) => {
  const checkbox = event.target.closest("[data-select-ticket]"); if (!checkbox) return;
  const id = Number(checkbox.dataset.selectTicket); checkbox.checked ? selectedTicketIds.add(id) : selectedTicketIds.delete(id);
  $("selected-ticket-count").textContent = `${selectedTicketIds.size} selected`;
});
$("select-page-tickets").addEventListener("change", (event) => { issues.forEach((item) => event.target.checked ? selectedTicketIds.add(item.id) : selectedTicketIds.delete(item.id)); render(); });
function openReassign(ids) {
  reassignIssueIds = ids;
  $("reassign-context").textContent = ids.length === 1 ? `Reassign ${issues.find((item) => item.id === ids[0])?.ref || "ticket"}.` : `Reassign ${ids.length} selected tickets to one Department Handler.`;
  const issue = issues.find((item) => item.id === ids[0]);
  $("reassign-target").innerHTML = `<option value="">Loading eligible Department Handlers…</option>`;
  $("reassign-error").textContent = ""; $("reassign-suggestion").textContent = "";
  $("reassign-dialog").showModal();
  api("/reassignment-options" + (issue ? `?category=${encodeURIComponent(issue.category)}&department_id=${issue.department_id}` : "")).then((result) => {
    $("reassign-target").innerHTML = `<option value="">Choose a Department Handler</option>` + result.items.map((agent) => `<option value="${agent.id}">${esc(agent.name)} · ${agent.open_workload}/${agent.capacity} open · Skills: ${esc(agent.skills.join(", ") || "Not specified")}</option>`).join("");
    $("reassign-suggestion").textContent = result.suggestion_reason || "Eligible Department Handlers are listed by current workload.";
    if (result.suggested_id) $("reassign-target").value = String(result.suggested_id);
  }).catch((e) => { $("reassign-error").textContent = e.message; });
}
$("reassign-cancel").addEventListener("click", () => $("reassign-dialog").close());
$("reassign-reason").addEventListener("change", () => { const other = $("reassign-reason").value === "Other"; $("reassign-other-wrap").hidden = !other; $("reassign-other").required = other; });
$("bulk-reassign-button").addEventListener("click", () => selectedTicketIds.size ? openReassign([...selectedTicketIds]) : toast("Select at least one ticket first."));
$("reassign-confirm").addEventListener("click", async () => {
  const reason = $("reassign-reason").value === "Other" ? $("reassign-other").value.trim() : $("reassign-reason").value;
  const targetId = Number($("reassign-target").value);
  if (!targetId || !reason) { $("reassign-error").textContent = "Choose a Department Handler and give a reason."; return; }
  const button = $("reassign-confirm"); button.disabled = true;
  try {
    if (reassignIssueIds.length === 1) await api(`/issues/${reassignIssueIds[0]}/reassign`, {method:"POST", body:{assigned_manager_id:targetId, reason}});
    else await api("/issues/reassign-bulk", {method:"POST", body:{issue_ids:reassignIssueIds, assigned_manager_id:targetId, reason}});
    selectedTicketIds.clear(); $("reassign-dialog").close(); toast("Ticket ownership updated."); await refresh();
  } catch (e) { $("reassign-error").textContent = e.message; } finally { button.disabled = false; }
});
document.querySelectorAll("[data-report-export]").forEach((button) => button.addEventListener("click", async () => {
  const previous = {
    status: $("q-status").value,
    search: $("q-text").value,
    from: $("q-date-from").value,
    to: $("q-date-to").value,
    department: $("q-department").value,
  };
  $("q-status").value = "all";
  $("q-text").value = "";
  $("q-date-from").value = "";
  $("q-date-to").value = "";
  $("q-department").value = "";
  await exportTickets(button.dataset.reportExport);
  $("q-status").value = previous.status;
  $("q-text").value = previous.search;
  $("q-date-from").value = previous.from;
  $("q-date-to").value = previous.to;
  $("q-department").value = previous.department;
}));
$("q-text").addEventListener("input", () => {
  issuePage = 1;
  if (searchTimer) clearTimeout(searchTimer);
  searchTimer = setTimeout(refresh, 250);
});
$("page-prev").addEventListener("click", () => {
  if (issuePage > 1) { issuePage -= 1; refresh(); }
});
$("page-next").addEventListener("click", () => {
  if (issuePage * PAGE_SIZE < issueTotal) { issuePage += 1; refresh(); }
});
$("list").addEventListener("click", (e) => {
  const tabButton = e.target.closest("[data-tab]");
  if (tabButton) {
    setTab(tabButton.dataset.tab);
    return;
  }
  const b = e.target.closest("[data-action]");
  const reassignButton = e.target.closest("[data-reassign]");
  if (reassignButton) {
    const id = Number(reassignButton.dataset.reassign);
    openReassign([id]);
    return;
  }
  if (!b) return;
  if (b.dataset.action === "retry") refresh();
  else if (b.dataset.action === "clear-filters") {
    $("q-status").value = "open";
    $("q-text").value = "";
    $("q-date-from").value = "";
    $("q-date-to").value = "";
    $("q-department").value = "";
    issuePage = 1;
    refresh();
  }
});

async function triage(id, patch) {
  try {
    const updated = await api("/issues/" + id, { method: "PATCH", body: patch });
    const idx = issues.findIndex((x) => x.id === id);
    if (idx >= 0) issues[idx] = updated;
    seen.set(id, updated.status);
    history[id] = updated.history;
    refresh();
    return true;
  } catch (e) {
    toast(e.message);
    return false;
  }
}

function fileToBase64(file) {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onerror = () => reject(new Error(`Could not read ${file.name}.`));
    reader.onload = () => resolve(String(reader.result).split(",", 2)[1] || "");
    reader.readAsDataURL(file);
  });
}

async function uploadAttachment(issueId, file) {
  const content_base64 = await fileToBase64(file);
  return api(`/issues/${issueId}/attachments`, {
    method: "POST",
    body: { filename: file.name, content_base64 },
  });
}

async function downloadAttachment(issueId, attachmentId) {
  const headers = new Headers();
  const devUser = store.get("devUser");
  if (devUser) headers.set("X-Dev-User", devUser);
  const response = await fetch(`/api/issues/${issueId}/attachments/${attachmentId}`, {
    credentials: "same-origin", headers, cache: "no-store",
  });
  if (!response.ok) throw new Error(response.status === 404 ? "Attachment not found." : "Could not download the attachment.");
  const blob = await response.blob();
  const link = document.createElement("a");
  link.href = URL.createObjectURL(blob);
  link.download = attachmentsByIssue[issueId]?.find((file) => file.id === attachmentId)?.filename || "ticket-attachment";
  link.click();
  URL.revokeObjectURL(link.href);
}

$("list").addEventListener("click", async (e) => {
  const aiButton = e.target.closest("[data-ai-draft]");
  if (aiButton) {
    const id = Number(aiButton.dataset.aiDraft);
    aiButton.disabled = true;
    try {
      const result = await api(`/issues/${id}/ai-draft`, { method: "POST" });
      const textarea = $("comment-" + id);
      if (textarea) { textarea.value = result.draft; textarea.focus(); }
      toast("AI draft added. Review it before posting.");
    } catch (error) { toast(error.message); }
    finally { aiButton.disabled = !window.IssueDeskState.aiEnabled; }
    return;
  }
  const uploadButton = e.target.closest("[data-upload-attachment]");
  if (uploadButton) {
    const id = Number(uploadButton.dataset.uploadAttachment);
    const input = $("attachment-file-" + id);
    const file = input.files[0];
    if (!file) { toast("Choose a file first."); return; }
    if (file.size > 5 * 1024 * 1024) { toast("Each attachment is limited to 5 MB."); return; }
    uploadButton.disabled = true;
    try {
      await uploadAttachment(id, file);
      const detail = await api(`/issues/${id}`);
      attachmentsByIssue[id] = detail.attachments || [];
      input.value = "";
      render();
      toast("Attachment uploaded.");
    } catch (error) { toast(error.message); }
    finally { uploadButton.disabled = false; }
    return;
  }
  const downloadButton = e.target.closest("[data-download-attachment]");
  if (downloadButton) {
    const id = Number(downloadButton.closest(".card").dataset.id);
    try { await downloadAttachment(id, Number(downloadButton.dataset.downloadAttachment)); }
    catch (error) { toast(error.message); }
    return;
  }
  const commentButton = e.target.closest("[data-comment-act]");
  if (commentButton) {
    const id = Number(commentButton.closest(".card").dataset.id);
    if (commentsOpen.has(id)) {
      commentsOpen.delete(id);
      render();
    } else {
      commentsOpen.add(id);
      const shouldLoad = !commentsByIssue[id] && !commentsLoading.has(id);
      if (shouldLoad) commentsLoading.add(id);
      render();
      if (shouldLoad) {
        try {
          const detail = await api("/issues/" + id);
          commentsByIssue[id] = detail.comments;
          attachmentsByIssue[id] = detail.attachments || [];
        } catch (error) {
          commentsOpen.delete(id);
          toast(error.message);
        } finally {
          commentsLoading.delete(id);
          render();
        }
      }
    }
    return;
  }
  const b = e.target.closest("[data-act]");
  if (!b) return;
  const id = Number(b.closest(".card").dataset.id), act = b.dataset.act;
  if (!["admin", "manager"].includes(me.role)) return;
  if (act === "toggle") {
    if (open.has(id)) open.delete(id);
    else {
      open.add(id);
      api("/issues/" + id).then((d) => { history[id] = d.history; render(); }).catch((error) => toast(error.message));
    }
    render();
  } else if (act === "start") triage(id, { status: "in_progress" });
  else if (act === "resolve") triage(id, { status: "resolved" });
  else if (act === "reopen") triage(id, { status: "in_progress" });
  else if (act === "save") {
    const patch = {
      status: $("st-" + id).value,
      priority: $("pr-" + id).value,
      priority_override_reason: $("override-" + id).value,
      assignee: $("as-" + id).value,
      admin_note: $("nt-" + id).value,
    };
    if (me.role === "admin") {
      const managerId = Number($("manager-" + id).value);
      const current = issues.find((issue) => issue.id === id);
      if (managerId && managerId !== current?.assigned_manager_id) {
        const reason = window.prompt("Reason for manual reassignment:");
        if (!reason || !reason.trim()) { toast("A reassignment reason is required."); return; }
        patch.assigned_manager_id = managerId;
        patch.routing_override_reason = reason.trim();
      }
    }
    const ok = await triage(id, patch);
    if (ok) { toast("Changes saved"); render(); }
  }
});

$("list").addEventListener("submit", async (e) => {
  const form = e.target.closest("[data-comment-form]");
  if (!form) return;
  e.preventDefault();
  const id = Number(form.dataset.commentForm);
  const textarea = form.querySelector('textarea[name="body"]');
  const body = textarea.value.trim();
  if (!body) {
    textarea.setAttribute("aria-invalid", "true");
    textarea.focus();
    return;
  }
  const submit = form.querySelector("button[type=submit]");
  submit.disabled = true;
  try {
    const is_internal = Boolean(form.querySelector('input[name="is_internal"]')?.checked);
    const comment = await api(`/issues/${id}/comments`, { method: "POST", body: { body, is_internal } });
    commentsByIssue[id].push(comment);
    textarea.value = "";
    textarea.blur();
    render();
    toast("Comment posted");
  } catch (error) {
    toast(error.message);
  } finally {
    submit.disabled = false;
  }
});

/* ---------- raise an issue ---------- */

$("form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const form = e.currentTarget;
  const submit = $("submit");
  const submitLabel = submit.querySelector(".submit-label");
  const title = $("f-title").value.trim(), desc = $("f-desc").value.trim(), err = $("formerr");
  err.textContent = "";
  $("f-title").removeAttribute("aria-invalid");
  $("f-desc").removeAttribute("aria-invalid");
  if (title.length < 3) { err.textContent = "Add a title with at least 3 characters."; $("f-title").setAttribute("aria-invalid", "true"); $("f-title").focus(); return; }
  if (desc.length < 10) { err.textContent = "Add at least 10 characters describing the problem."; $("f-desc").setAttribute("aria-invalid", "true"); $("f-desc").focus(); return; }
  if (!form.reportValidity()) return;
  const files = Array.from($("f-attachments").files || []);
  if (files.length > 10) { err.textContent = "Attach no more than 10 files."; return; }
  if (files.some((file) => file.size > 5 * 1024 * 1024)) { err.textContent = "Each attachment is limited to 5 MB."; return; }
  const body = { title, description: desc, ticket_type: $("f-type").value, category: $("f-cat").value, priority: $("f-pri").value };
  if (me.department_id) body.department_id = me.department_id;
  else if ($("f-dept").value) body.department_id = Number($("f-dept").value);
  submit.disabled = true;
  submit.setAttribute("aria-busy", "true");
  submitLabel.textContent = "Submitting…";
  try {
    const created = await api("/issues", { method: "POST", body });
    $("f-title").value = "";
    $("f-desc").value = "";
    $("f-attachments").value = "";
    priorityPreview.refresh();
    issuePage = 1;
    $("receipt-ref").textContent = created.ref;
    $("receipt-department").textContent = created.department || $("f-dept-readonly").textContent || $("f-dept").selectedOptions[0]?.textContent || "Department";
    $("receipt-routing").textContent = created.assigned_manager
      ? `Routed to ${created.assigned_manager}`
      : "Unassigned. A System Admin will assign this ticket.";
    $("ticket-receipt").hidden = false;
    $("ticket-receipt").scrollIntoView({ behavior: "smooth", block: "nearest" });
    showTicketStage("raised", created);
    let failedUploads = 0;
    for (const file of files) {
      try { await uploadAttachment(created.id, file); }
      catch (error) { failedUploads += 1; }
    }
    if (failedUploads) toast(`Ticket was created, but ${failedUploads} attachment(s) did not upload. Add them from the ticket conversation.`);
  } catch (ex) {
    err.textContent = ex.message;
  } finally {
    submit.removeAttribute("aria-busy");
    submitLabel.textContent = "Submit ticket";
    submit.disabled = me.role === "employee" && !(me.employee_id && me.designation);
  }
});

$("receipt-dismiss").addEventListener("click", () => {
  $("ticket-receipt").hidden = true;
  $("f-title").focus();
});

/* ---------- admin: people and programmes ---------- */

async function loadTicketAdmins() {
  try {
    users = await api("/ticket-admins");
    const previous = $("q-owner").value || $("q-owner").dataset.pendingValue || "";
    $("q-owner").innerHTML = `<option value="">All Department Handlers</option>` + users.map((agent) => `<option value="${agent.id}">${esc(agent.name)}${agent.is_active && agent.manager_available ? "" : " (unavailable)"}</option>`).join("");
    if (previous) $("q-owner").value = previous;
    const selectedReportOwner = $("report-owner").value;
    $("report-owner").innerHTML = `<option value="">All Department Handlers</option>` + users.map((agent) => `<option value="${agent.id}">${esc(agent.name)}</option>`).join("");
    if (selectedReportOwner) $("report-owner").value = selectedReportOwner;
  }
  catch (error) { toast(error.message); }
}

async function loadUsers() {
  if (me.role !== "admin") return;
  try {
    [users, routes, accessRequests, activityEvents, supportCategories, caprSettings] = await Promise.all([
      api("/users"), api("/routing"), api("/access-requests"), api("/audit?page=1&page_size=50"), api("/admin/categories"), api("/capr-mode"),
    ]);
    caprMode = caprSettings.mode;
    $("capr-mode").value = caprMode;
    $("capr-mode-source").textContent = caprSettings.source === "database"
      ? "Shared setting stored in the application database."
      : "Using the deployment CAPR_MODE environment default until this setting is saved.";
    renderUsers();
    const previousOwner = $("q-owner").value || $("q-owner").dataset.pendingValue || "";
    $("q-owner").innerHTML = `<option value="">All Department Handlers</option>` + users.filter((agent) => agent.role === "manager").map((agent) => `<option value="${agent.id}">${esc(agent.name)}${agent.is_active && agent.manager_available ? "" : " (unavailable)"}</option>`).join("");
    if (previousOwner) $("q-owner").value = previousOwner;
    const selectedReportOwner = $("report-owner").value;
    $("report-owner").innerHTML = `<option value="">All Department Handlers</option>` + users.filter((agent) => agent.role === "manager").map((agent) => `<option value="${agent.id}">${esc(agent.name)}</option>`).join("");
    if (selectedReportOwner) $("report-owner").value = selectedReportOwner;
    renderManagerProfile();
    renderRoutes();
    renderAccessRequests();
    renderActivityLog();
    renderCategories();
  } catch (e) { toast(e.message); }
}

function renderCategories() {
  const table = $("support-categories");
  if (!table) return;
  table.innerHTML = `<thead><tr><th>Category</th><th>Status</th><th></th></tr></thead><tbody>${supportCategories.map((category) => `<tr><td>${esc(category.name)}</td><td>${category.is_active ? "Active" : "Inactive"}</td><td><button class="btn" type="button" data-category-active="${category.id}" data-active="${!category.is_active}">${category.is_active ? "Deactivate" : "Reactivate"}</button></td></tr>`).join("")}</tbody>`;
}

$("category-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const error = $("category-err");
  error.textContent = "";
  const button = event.currentTarget.querySelector('button[type="submit"]');
  button.disabled = true;
  try {
    await api("/admin/categories", { method: "POST", body: { name: $("new-category").value.trim() } });
    $("new-category").value = "";
    [options, supportCategories] = await Promise.all([api("/options"), api("/admin/categories")]);
    fillSelects();
    renderCategories();
    toast("Ticket category added.");
  } catch (errorResponse) { error.textContent = errorResponse.message; }
  finally { button.disabled = false; }
});

$("support-categories").addEventListener("click", async (event) => {
  const button = event.target.closest("[data-category-active]");
  if (!button) return;
  button.disabled = true;
  try {
    await api(`/admin/categories/${button.dataset.categoryActive}`, {
      method: "PATCH", body: { is_active: button.dataset.active === "true" },
    });
    [options, supportCategories] = await Promise.all([api("/options"), api("/admin/categories")]);
    fillSelects();
    renderCategories();
    toast("Ticket category updated.");
  } catch (error) { toast(error.message); button.disabled = false; }
});

function renderActivityLog() {
  const table = $("activity-log");
  if (!table) return;
  if (!activityEvents.length) {
    table.innerHTML = `<caption>No recorded activity yet.</caption>`;
    return;
  }
  table.innerHTML = `<thead><tr><th>When</th><th>Actor</th><th>Action</th><th>Record</th></tr></thead><tbody>${activityEvents.map((event) => {
    const details = Object.entries(event.details || {}).map(([key, value]) => `${key}: ${typeof value === "object" ? JSON.stringify(value) : value}`).join(" · ");
    return `<tr><td>${new Date(event.created_at).toLocaleString()}</td><td>${esc(event.actor_email || "System")}</td><td>${esc(event.action)}</td><td>${esc(event.object_type)} #${esc(event.object_id)}${details ? `<small class="activity-details">${esc(details)}</small>` : ""}</td></tr>`;
  }).join("")}</tbody>`;
}

function renderManagerProfile() {
  const select = $("manager-profile-user");
  const selectedId = Number(select.value);
  const managers = users.filter((user) => user.role === "manager");
  select.innerHTML = managers.map((user) => `<option value="${user.id}">${esc(user.name)} · ${esc(user.department || "Organization-wide")}</option>`).join("");
  if (managers.some((user) => user.id === selectedId)) select.value = String(selectedId);
  const manager = managers.find((user) => user.id === Number(select.value));
  select.disabled = !manager;
  $("manager-capacity").disabled = !manager;
  $("manager-skills").disabled = !manager;
  $("manager-available").disabled = !manager;
  if (!manager) return;
  $("manager-capacity").value = manager.manager_capacity || 10;
  $("manager-skills").value = (manager.manager_skills || []).join(", ");
  $("manager-available").checked = Boolean(manager.manager_available);
}

$("manager-profile-user").addEventListener("change", renderManagerProfile);
$("manager-profile-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const error = $("manager-profile-err");
  error.textContent = "";
  const button = event.currentTarget.querySelector('button[type="submit"]');
  button.disabled = true;
  const id = Number($("manager-profile-user").value);
  const skills = $("manager-skills").value.split(",").map((value) => value.trim()).filter(Boolean);
  try {
    const updated = await api(`/users/${id}`, { method: "PATCH", body: {
      manager_available: $("manager-available").checked,
      manager_capacity: Number($("manager-capacity").value),
      manager_skills: skills,
    }});
    users = users.map((user) => user.id === id ? updated : user);
    renderManagerProfile();
    renderRoutes();
    toast("Department handler settings saved");
  } catch (ex) {
    error.textContent = ex.message;
  } finally {
    button.disabled = false;
  }
});

$("capr-mode-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const error = $("capr-mode-err");
  error.textContent = "";
  const button = event.currentTarget.querySelector('button[type="submit"]');
  button.disabled = true;
  try {
    const saved = await api("/capr-mode", { method: "PUT", body: { mode: $("capr-mode").value } });
    caprMode = saved.mode;
    $("capr-mode-source").textContent = "Shared setting stored in the application database.";
    toast(`CAPR assignment mode set to ${saved.mode}.`);
  } catch (saveError) {
    error.textContent = saveError.message;
  } finally {
    button.disabled = false;
  }
});

function renderUsers() {
  const deptOpts = (cur) => `<option value="">Not set</option>` +
    departments.map((d) => `<option value="${d.id}" ${d.id === cur ? "selected" : ""}>${esc(d.name)}</option>`).join("");
  const roleName = { admin: "System Admin", employee: "Employee", manager: "Department Handler", supervisor: "Department Head", director: "Director" };
  $("users").innerHTML = `<thead><tr><th>Name</th><th>Email</th><th>Employee ID</th><th>Designation</th><th>Department</th><th>Role</th><th>Active</th></tr></thead><tbody>` +
    users.map((u) => `<tr data-uid="${u.id}"><td>${esc(u.name)}</td><td>${esc(u.email)}</td>
      <td><input data-field="employee_id" aria-label="Employee ID for ${esc(u.name)}" maxlength="50" value="${esc(u.employee_id || "")}"></td>
      <td><input data-field="designation" aria-label="Designation for ${esc(u.name)}" maxlength="120" value="${esc(u.designation || "")}"></td>
      <td><select data-field="department_id" aria-label="Department for ${esc(u.name)}">${deptOpts(u.department_id)}</select></td>
      <td><select data-field="role" aria-label="Role for ${esc(u.name)}">
        ${Object.entries(roleName).map(([role, label]) => `<option value="${role}" ${u.role === role ? "selected" : ""}>${label}</option>`).join("")}
      </select></td><td><input type="checkbox" data-field="is_active" aria-label="Active access for ${esc(u.name)}" ${u.is_active ? "checked" : ""}></td></tr>`).join("") + `</tbody>`;
}

function renderRoutes() {
  const selectedDepartment = Number($("route-department").value);
  const managers = users.filter((u) => u.role === "manager" && u.is_active && u.department_id === selectedDepartment);
  $("route-manager").innerHTML = managers.length
    ? managers.map((manager) => `<option value="${manager.id}">${esc(manager.name)} ? ${esc(manager.department || "No department")}</option>`).join("")
    : `<option value="">No active department handlers</option>`;
  $("routes").innerHTML = routes.length
    ? `<thead><tr><th>Department</th><th>Problem category</th><th>Department handler</th><th>Availability</th><th>Open capacity</th><th>Action</th></tr></thead><tbody>` +
      routes.map((route) => `<tr><td>${esc(route.department)}</td><td>${route.category === "*" ? "Default" : esc(route.category)}</td><td>${esc(route.manager)}</td><td>${route.manager_available ? "Available" : "Unavailable"}</td><td>${route.manager_capacity}</td><td><button class="btn" type="button" data-remove-route="${route.id}">Remove route</button></td></tr>`).join("") + `</tbody>`
    : `<caption>No department routes are configured. Provisioned department handlers will be used as department defaults.</caption>`;
}

function renderAccessRequests() {
  const table = $("access-requests");
  if (!accessRequests.length) {
    table.innerHTML = `<caption>No pending access requests.</caption>`;
    return;
  }
  const roleName = { employee: "Employee", manager: "Department Handler", supervisor: "Department Head", director: "Director", admin: "System Admin" };
  const deptOptions = (requested, allowAll = false) =>
    `<option value="">${allowAll ? "No department" : "Choose department"}</option>` +
    departments.map((department) => `<option value="${department.id}" ${department.name.toLowerCase() === requested.toLowerCase() ? "selected" : ""}>${esc(department.name)}</option>`).join("");
  table.innerHTML = `<thead><tr><th>Requester</th><th>Role requested</th><th>Department requested</th><th>Assign department</th><th>Actions</th></tr></thead><tbody>` +
    accessRequests.map((request) => `<tr data-request-id="${request.id}">
      <td>${esc(request.name)}<br><span class="hint">${esc(request.email)}</span>${request.requested_role === "employee" ? `<br><span class="hint">Employee ID: ${esc(request.employee_id)} · ${esc(request.designation)}</span>` : ""}${request.message ? `<br><span class="hint">${esc(request.message)}</span>` : ""}</td>
      <td>${roleName[request.requested_role] || esc(request.requested_role)}</td>
      <td>${esc(request.requested_department || "Not specified")}</td>
      <td>${request.requested_role === "admin" ? `<span class="hint">Organization-wide</span>` : `<select data-request-department aria-label="Department to assign to ${esc(request.name)}">${deptOptions(request.requested_department)}</select>`}</td>
      <td><button class="btn primary" type="button" data-access-action="approve">Approve</button> <button class="btn" type="button" data-access-action="reject">Reject</button></td>
    </tr>`).join("") + `</tbody>`;
}

$("access-requests").addEventListener("click", async (event) => {
  const button = event.target.closest("[data-access-action]");
  if (!button) return;
  const row = button.closest("tr[data-request-id]");
  const id = Number(row.dataset.requestId);
  try {
    if (button.dataset.accessAction === "approve") {
      const role = accessRequests.find((request) => request.id === id).requested_role;
      const departmentSelect = row.querySelector("[data-request-department]");
      const selected = departmentSelect ? departmentSelect.value : "";
      const departmentId = selected ? Number(selected) : null;
      if (!departmentId && role === "employee") {
        toast("Choose a department before approving this employee.");
        return;
      }
      await api(`/access-requests/${id}/approve`, {
        method: "POST",
        body: { department_id: departmentId },
      });
      toast("Access approved. The user can set a password from Forgot password on the login page.");
    } else {
      await api(`/access-requests/${id}/reject`, { method: "POST" });
      toast("Access request rejected.");
    }
    await loadUsers();
  } catch (error) {
    toast(error.message);
  }
});

$("programme-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const error = $("programme-err");
  error.textContent = "";
  const button = event.currentTarget.querySelector('button[type="submit"]');
  button.disabled = true;
  try {
    await api("/departments", { method: "POST", body: { name: $("new-programme").value.trim() } });
    departments = await api("/departments");
    event.currentTarget.reset();
    fillSelects();
    toast("Department added");
  } catch (ex) {
    error.textContent = ex.message;
  } finally {
    button.disabled = false;
  }
});
$("route-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const error = $("route-err");
  error.textContent = "";
  const managerId = Number($("route-manager").value);
  if (!managerId) { error.textContent = "Choose a department handler."; return; }
  try {
    await api("/routing", {
      method: "PUT",
      body: {
        department_id: Number($("route-department").value),
        category: $("route-category").value,
        manager_id: managerId,
      },
    });
    routes = await api("/routing");
    renderRoutes();
    toast("Ticket route saved");
  } catch (errorResponse) {
    error.textContent = errorResponse.message;
  }
});

$("route-department").addEventListener("change", renderRoutes);

$("routes").addEventListener("click", async (e) => {
  const button = e.target.closest("[data-remove-route]");
  if (!button) return;
  try {
    await api("/routing/" + button.dataset.removeRoute, { method: "DELETE" });
    routes = await api("/routing");
    renderRoutes();
    toast("Category override removed");
  } catch (error) {
    toast(error.message);
  }
});
$("users").addEventListener("change", async (e) => {
  const sel = e.target.closest("[data-field]");
  if (!sel) return;
  const field = sel.dataset.field, uid = Number(sel.closest("tr").dataset.uid);
  if (field === "department_id" && !sel.value) { loadUsers(); return; }
  try {
    const value = field === "is_active"
      ? sel.checked
      : field === "role" || field === "employee_id" || field === "designation"
        ? sel.value
        : Number(sel.value);
    await api("/users/" + uid, { method: "PATCH", body: { [field]: value } });
    toast("Saved");
  } catch (ex) {
    toast(ex.message);
  }
  loadUsers();
});

start().catch((error) => fatal(error && error.message ? error.message : "The workspace could not start."));
