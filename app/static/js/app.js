"use strict";

const $ = (id) => document.getElementById(id);
const esc = (s) =>
  String(s == null ? "" : s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const store = window.IssueDeskStorage;
const { api } = window.IssueDeskApi;
const priorityPreview = window.PriorityPreview.create(api);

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

const STATUS = { new: "New", in_progress: "In progress", waiting: "Waiting for requester", resolved: "Resolved", closed: "Closed" };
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
    me.role === "employee" &&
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
  role.textContent = { admin: "System Admin", employee: "Employee", manager: "Agent / Ticket Admin", supervisor: "Manager", director: "Director" }[me.role] || me.role;
  role.classList.toggle("admin", me.role === "admin");
  $("profile-name").value = me.name || "";
  $("profile-employee-id").value = me.employee_id || "";
  $("profile-designation").value = me.designation || "";
  $("profile-employee-id").required = me.role === "employee";
  $("profile-designation").required = me.role === "employee";
  $("profile-email").textContent = me.email || "";
  $("profile-role").textContent = role.textContent;
  $("profile-programme").textContent = ["supervisor", "director"].includes(me.role) ? "Organization-wide" : (me.department || "Not assigned");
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
  $("unassigned-filter").hidden = !(admin || ["supervisor", "director"].includes(me.role));
  $("tab-people").hidden = !admin;
  $("tab-raise").hidden = !canRaise;
  document.querySelector(".sidebar-callout").hidden = !canRaise;
  $("issues-description").textContent = {
    admin: "System administration and organization-wide ticket oversight.",
    manager: "Handle tickets assigned to you and tickets you raised.",
    supervisor: "View the organization queue and reassign tickets to available Ticket Admins.",
    director: "Track organization-wide tickets and reassign work to available Ticket Admins.",
    employee: "Follow progress on the tickets you raised.",
  }[me.role];
  if (me.role !== "admin") $("q-status").value = "all";
  fillSelects();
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
  requesterRecord.hidden = me.role !== "employee";
  if (me.role === "employee") {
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
  $("f-dept").disabled = departments.length === 0;
  $("f-dept-hint").textContent = "Select the department where the issue needs support. Your role permissions still control which tickets you can view.";
  $("q-department").innerHTML = `<option value="">All departments</option>` + departments
    .map((d) => `<option value="${d.id}">${esc(d.name)}</option>`).join("");
  $("f-cat").innerHTML = options.categories.map((c) => `<option>${esc(c)}</option>`).join("");
  $("department-list").innerHTML = departments.map((department) =>
    `<span class="program-chip">${esc(department.name)}</span>`
  ).join("");
  $("route-category").innerHTML = `<option value="*">Default — all categories</option>` +
    options.categories.map((category) => `<option value="${esc(category)}">${esc(category)}</option>`).join("");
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
  ["overview", "raise", "issues", "help", "people", "profile"].forEach((t) => {
    $("view-" + t).hidden = t !== name;
    const button = $("tab-" + t);
    if (t === name) button.setAttribute("aria-current", "page");
    else button.removeAttribute("aria-current");
  });
  const titles = {
    overview: ["Operations overview", "Ticket workload and service risk across the organization."],
    raise: ["Raise a support ticket", "Problem categories route tickets to available Ticket Admins across the organization."],
    issues: ["Ticket queue", {
      admin: "Manage system access and oversee organization-wide ticket operations.",
      manager: "Work tickets assigned to you and review tickets you raised.",
      supervisor: "View the organization queue and reassign tickets to available Ticket Admins.",
      director: "Track organization-wide tickets and reassign work to available Ticket Admins.",
      employee: "Follow each ticket you raised through resolution.",
    }[me.role]],
    help: ["Help articles", "Search quick guidance and find the right next step."],
    people: ["System administration", "Manage departments, access, Ticket Admin capacity and category routing."],
    profile: ["My profile", "Update the employee details recorded with your tickets."],
  };
  $("page-title").textContent = titles[name][0];
  $("page-subtitle").textContent = titles[name][1];
  document.title = `${titles[name][0]} | TNS Help Desk`;
  if (name === "people") loadUsers();
  if (name === "issues") refresh();
  if (name === "overview") loadOverview();
  if (name === "help") renderHelpArticles();
}
document.querySelectorAll("[data-tab]").forEach((b) => b.addEventListener("click", () => setTab(b.dataset.tab)));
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
      ["Needs an owner", summary.unassigned_open || 0, "Tickets without an available Ticket Admin", "violet"],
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
      : `<p class="hint">No Ticket Admin workload to show.</p>`;
    const departmentRows = Object.entries(summary.by_department || {}).sort((a, b) => b[1] - a[1]);
    $("department-report").innerHTML = departmentRows.length
      ? departmentRows.map(([name, count]) => `<div class="report-bar-row"><span>${esc(name)}</span><span class="report-bar-track"><span style="width:${summary.total ? Math.max(2, count / summary.total * 100) : 0}%"></span></span><strong>${count}</strong></div>`).join("")
      : `<p class="hint">No ticket records to report by department.</p>`;
    const priorityOrder = { critical: 0, high: 1, normal: 2, low: 3 };
    const priorityRows = Object.entries(summary.by_priority || {}).sort((a, b) => (priorityOrder[a[0]] ?? 4) - (priorityOrder[b[0]] ?? 4));
    $("priority-report").innerHTML = priorityRows.length
      ? priorityRows.map(([name, count]) => `<div class="report-bar-row"><span>${esc(PRI[name] || name)}</span><span class="report-bar-track"><span style="width:${summary.total ? Math.max(2, count / summary.total * 100) : 0}%"></span></span><strong>${count}</strong></div>`).join("")
      : `<p class="hint">No ticket records to report by priority.</p>`;
    $("overview-risk").innerHTML = `<button class="risk-row" type="button" data-open-filter="unassigned"><span class="risk-dot risk-red"></span><span><strong>${summary.unassigned_open || 0} without an owner</strong><small>Assign an available Ticket Admin to resolve these tickets.</small></span><span aria-hidden="true">›</span></button>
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

async function refresh() {
  try {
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

function renderTicketTable() {
  const table = $("ticket-table");
  if (!issues.length) {
    table.innerHTML = `<caption>No tickets match these filters. Adjust the date or status filters, or switch to card view.</caption>`;
    return;
  }
  table.innerHTML = `<thead><tr><th>Ticket</th><th>Summary</th><th>Type</th><th>Status</th><th>Priority</th><th>Problem category</th><th>Department</th><th>Requester</th><th>Ticket Admin</th><th>Created</th><th></th></tr></thead><tbody>${issues.map((issue) => `<tr>
    <td>${esc(issue.ref)}</td><td>${esc(issue.title)}</td><td>${issue.ticket_type === "service_request" ? "Service request" : "Incident"}</td><td>${esc(STATUS[issue.status])}</td>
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
  ["Employee email", "employee_email"], ["Ticket Admin", "assigned_manager"],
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
        toast(`${i.ref} is now ${STATUS[i.status]}`);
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
  const canComment = me.role === "admin" || me.role === "employee" || canManage;
  const canSeeEmployeeRecord = ["employee", "manager", "supervisor", "admin"].includes(me.role);
  let h = `<article class="card ${i.status === "new" ? "is-new" : ""} ${!i.assigned_manager ? "is-exception" : ""}" data-id="${i.id}">
    <div class="top"><span class="id">Ticket ${esc(i.ref)}</span><span class="pill s-${i.status}">${STATUS[i.status]}</span>
    <span class="pill p-${i.priority}">${PRI[i.priority]}</span><span class="pill dept">${esc(i.department)}</span>
    <span class="pill dept">${i.ticket_type === "service_request" ? "Service request" : "Incident"}</span><span class="pill dept">${esc(i.category)}</span>${!i.assigned_manager ? `<span class="pill routing-exception">Needs an owner</span>` : ""}</div>
    <h3>${esc(i.title)}</h3><p>${esc(i.description)}</p>
    <div class="meta">Raised by ${esc(i.employee_name || i.raised_by)} · ${ago(i.created_at)} · Ticket Admin: ${esc(i.assigned_manager || "Unassigned")}${i.assignee ? " · Assigned to " + esc(i.assignee) : ""}</div>`;
  if (canSeeEmployeeRecord) h += `<div class="requester-detail"><span><b>Employee name</b> ${esc(i.employee_name || i.raised_by || "Not provided")}</span><span><b>Employee ID</b> ${esc(i.employee_id || "Not provided")}</span><span><b>Designation</b> ${esc(i.designation || "Not provided")}</span><span><b>Email</b> ${esc(i.employee_email || i.raised_by_email)}</span></div>`;
  if (i.routing_reason) h += `<p class="field-hint routing-reason">${esc(i.routing_reason)}</p>`;
  if (canAssign) {
    h += "<div class=\"actions\"><label for=\"assign-" + i.id + "\">Reassign to Ticket Admin</label><select id=\"assign-" + i.id + "\"><option value=\"\">Choose an available Ticket Admin</option>";
    h += users.filter((agent) => agent.role === "manager" && agent.is_active && agent.manager_available)
      .map((agent) => "<option value=\"" + agent.id + "\"" + (agent.id === i.assigned_manager_id ? " selected" : "") + ">" + esc(agent.name) + " · " + esc(agent.department || "Organization-wide") + "</option>").join("");
    h += "</select><button class=\"btn\" type=\"button\" data-reassign=\"" + i.id + "\">Assign</button></div>";
  }
  if (i.admin_note) h += `<div class="note"><b>Admin update:</b> ${esc(i.admin_note)}</div>`;
  if (!["resolved", "closed"].includes(i.status) && i.resolution_target_hours) {
    const deadline = new Date(new Date(i.created_at).getTime() + i.resolution_target_hours * 3600000);
    const deadlineTone = i.sla_status === "Breached" ? "sla-breached" : i.sla_status === "At Risk" ? "sla-at-risk" : "sla-on-track";
    h += `<p class="sla-deadline ${deadlineTone}"><strong>Provisional resolution target:</strong> ${deadline.toLocaleString()} <span>· Overall SLA ${esc(i.sla_status || "Within SLA")}</span></p>`;
  }
  h += `<p class="field-hint">Priority assessment: ${esc(i.priority_reason || "Not available")}${i.priority_reported && i.priority_reported !== i.priority ? ` · Reported as ${esc(PRI[i.priority_reported] || i.priority_reported)}` : ""}${i.priority_override_reason ? ` · Ticket Admin override: ${esc(i.priority_override_reason)}` : ""}</p>`;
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
      </form>` : `<p class="field-hint">Read-only tracking: only the assigned Ticket Admin or system administrator can respond or add files.</p>`}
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
        ${me.role === "admin" ? `<div class="field full"><label for="manager-${i.id}">Ticket administrator</label><select id="manager-${i.id}"><option value="">Choose a ticket administrator</option>${users.filter((u) => u.role === "manager" && u.is_active).map((u) => `<option value="${u.id}" ${u.id === i.assigned_manager_id ? "selected" : ""}>${esc(u.name)} · ${esc(u.email)}</option>`).join("")}</select><span class="field-hint">Ownership can move to any active ticket administrator across the organization.</span></div>` : ""}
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
        ? "Every open ticket has an assigned Ticket Admin."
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
          ? "All open tickets currently have an assigned Ticket Admin."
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
  const id = Number(button.dataset.openTicket);
  issueViewMode = "cards";
  open.add(id);
  updateTicketView();
  try {
    const detail = await api(`/issues/${id}`);
    history[id] = detail.history;
    commentsByIssue[id] = detail.comments;
    attachmentsByIssue[id] = detail.attachments || [];
    commentsOpen.add(id);
    render();
  } catch (error) { toast(error.message); }
});
$("list").addEventListener("focusout", () => setTimeout(() => { if (pending) render(); }, 0));
$("q-status").addEventListener("change", () => { issuePage = 1; refresh(); });
$("q-date-from").addEventListener("change", () => { issuePage = 1; refresh(); });
$("q-date-to").addEventListener("change", () => { issuePage = 1; refresh(); });
$("q-department").addEventListener("change", () => { issuePage = 1; refresh(); });
$("export-csv").addEventListener("click", () => exportTickets("csv"));
$("export-print").addEventListener("click", () => exportTickets("print"));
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
    const current = issues.find((issue) => issue.id === id);
    const agentId = Number($("assign-" + id).value);
    if (!agentId || agentId === current?.assigned_manager_id) { toast("Choose a different available Ticket Admin."); return; }
    const reason = window.prompt("Why is this ticket being reassigned?");
    if (!reason || !reason.trim()) { toast("A reassignment reason is required."); return; }
    triage(id, { assigned_manager_id: agentId, routing_override_reason: reason.trim() }).then((ok) => {
      if (ok) { toast("Ticket reassigned."); refresh(); }
    });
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
  const title = $("f-title").value.trim(), desc = $("f-desc").value.trim(), err = $("formerr");
  err.textContent = "";
  $("f-title").removeAttribute("aria-invalid");
  $("f-desc").removeAttribute("aria-invalid");
  if (title.length < 3) { err.textContent = "Add a title with at least 3 characters."; $("f-title").setAttribute("aria-invalid", "true"); $("f-title").focus(); return; }
  if (desc.length < 10) { err.textContent = "Add at least 10 characters describing the problem."; $("f-desc").setAttribute("aria-invalid", "true"); $("f-desc").focus(); return; }
  const files = Array.from($("f-attachments").files || []);
  if (files.length > 10) { err.textContent = "Attach no more than 10 files."; return; }
  if (files.some((file) => file.size > 5 * 1024 * 1024)) { err.textContent = "Each attachment is limited to 5 MB."; return; }
  const body = { title, description: desc, ticket_type: $("f-type").value, category: $("f-cat").value, priority: $("f-pri").value };
  body.department_id = Number($("f-dept").value);
  $("submit").disabled = true;
  try {
    const created = await api("/issues", { method: "POST", body });
    $("f-title").value = "";
    $("f-desc").value = "";
    $("f-attachments").value = "";
    priorityPreview.refresh();
    issuePage = 1;
    $("receipt-ref").textContent = created.ref;
    $("receipt-department").textContent = created.department || $("f-dept").selectedOptions[0]?.textContent || "Department";
    $("receipt-routing").textContent = created.assigned_manager
      ? `Routed to ${created.assigned_manager}`
      : "Waiting for Ticket Admin assignment";
    $("ticket-receipt").hidden = false;
    $("ticket-receipt").scrollIntoView({ behavior: "smooth", block: "nearest" });
    toast(`Ticket ${created.ref} saved.`);
    let failedUploads = 0;
    for (const file of files) {
      try { await uploadAttachment(created.id, file); }
      catch (error) { failedUploads += 1; }
    }
    if (failedUploads) toast(`Ticket was created, but ${failedUploads} attachment(s) did not upload. Add them from the ticket conversation.`);
  } catch (ex) {
    err.textContent = ex.message;
  }
  $("submit").disabled = false;
});

$("receipt-dismiss").addEventListener("click", () => {
  $("ticket-receipt").hidden = true;
  $("f-title").focus();
});

/* ---------- admin: people and programmes ---------- */

async function loadTicketAdmins() {
  try { users = await api("/ticket-admins"); }
  catch (error) { toast(error.message); }
}

async function loadUsers() {
  if (me.role !== "admin") return;
  try {
    [users, routes, accessRequests, activityEvents, supportCategories, caprSettings] = await Promise.all([
      api("/users"), api("/category-routing"), api("/access-requests"), api("/audit?page=1&page_size=50"), api("/admin/categories"), api("/capr-mode"),
    ]);
    caprMode = caprSettings.mode;
    $("capr-mode").value = caprMode;
    $("capr-mode-source").textContent = caprSettings.source === "database"
      ? "Shared setting stored in the application database."
      : "Using the deployment CAPR_MODE environment default until this setting is saved.";
    renderUsers();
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
    toast("Manager capacity and skills saved");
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
  const roleName = { admin: "System Admin", employee: "Employee", manager: "Agent / Ticket Admin", supervisor: "Manager", director: "Director" };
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
  const managers = users.filter((u) => u.role === "manager" && u.is_active);
  $("route-manager").innerHTML = managers.length
    ? managers.map((manager) => `<option value="${manager.id}">${esc(manager.name)} — ${esc(manager.email)}</option>`).join("")
    : `<option value="">No active ticket administrators</option>`;
  $("routes").innerHTML = routes.length
    ? `<thead><tr><th>Problem category</th><th>Ticket administrator</th><th>Availability</th><th>Open capacity</th><th>Action</th></tr></thead><tbody>` +
      routes.map((route) => `<tr><td>${route.category === "*" ? "Default — any category" : esc(route.category)}</td><td>${esc(route.manager)}</td><td>${route.manager_available ? "Available" : "Unavailable"}</td><td>${route.manager_capacity}</td><td><button class="btn" type="button" data-remove-route="${route.id}">Remove candidate</button></td></tr>`).join("") + `</tbody>`
    : `<caption>No manual category routes. Skills and workload will select from available ticket administrators.</caption>`;
}

function renderAccessRequests() {
  const table = $("access-requests");
  if (!accessRequests.length) {
    table.innerHTML = `<caption>No pending access requests.</caption>`;
    return;
  }
  const roleName = { employee: "Employee", manager: "Agent / Ticket Admin", supervisor: "Manager", director: "Director", admin: "System Admin" };
  const deptOptions = (requested, allowAll = false) =>
    `<option value="">${allowAll ? "No department" : "Choose department"}</option>` +
    departments.map((department) => `<option value="${department.id}" ${department.name.toLowerCase() === requested.toLowerCase() ? "selected" : ""}>${esc(department.name)}</option>`).join("");
  table.innerHTML = `<thead><tr><th>Requester</th><th>Role requested</th><th>Department requested</th><th>Assign department</th><th>Actions</th></tr></thead><tbody>` +
    accessRequests.map((request) => `<tr data-request-id="${request.id}">
      <td>${esc(request.name)}<br><span class="hint">${esc(request.email)}</span>${request.requested_role === "employee" ? `<br><span class="hint">Employee ID: ${esc(request.employee_id)} · ${esc(request.designation)}</span>` : ""}${request.message ? `<br><span class="hint">${esc(request.message)}</span>` : ""}</td>
      <td>${roleName[request.requested_role] || esc(request.requested_role)}</td>
      <td>${esc(request.requested_department || "Not specified")}</td>
      <td>${["admin", "supervisor"].includes(request.requested_role) ? `<span class="hint">Organization-wide</span>` : `<select data-request-department aria-label="Department to assign to ${esc(request.name)}">${deptOptions(request.requested_department)}</select>`}</td>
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
  if (!managerId) { error.textContent = "Choose a ticket administrator."; return; }
  try {
    await api("/category-routing", {
      method: "PUT",
      body: {
        category: $("route-category").value,
        manager_id: managerId,
      },
    });
    routes = await api("/category-routing");
    renderRoutes();
    toast("Ticket route saved");
  } catch (errorResponse) {
    error.textContent = errorResponse.message;
  }
});

$("routes").addEventListener("click", async (e) => {
  const button = e.target.closest("[data-remove-route]");
  if (!button) return;
  try {
    await api("/category-routing/" + button.dataset.removeRoute, { method: "DELETE" });
    routes = await api("/category-routing");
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
