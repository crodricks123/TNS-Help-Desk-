"use strict";

/** Central in-memory state for the help-desk browser application. */
const issueDeskState = {
  me: null,
  aiEnabled: false,
  caprMode: "active",
  caprSettings: { mode: "active", source: "environment default" },
  departments: [],
  supportCategories: [],
  options: null,
  issues: [],
  users: [],
  routes: [],
  accessRequests: [],
  activityEvents: [],
  firstLoad: true,
  pending: false,
  hasLoadedIssues: false,
  refreshErrorShown: false,
  refreshTimer: null,
  autoRefreshPaused: false,
  issuePage: 1,
  issueViewMode: "cards",
  issueTotal: 0,
  queueNewCount: 0,
  searchTimer: null,
  seen: new Map(),
  openPanels: new Set(),
  ticketHistory: Object.create(null),
  commentsOpen: new Set(),
  commentsByIssue: Object.create(null),
  attachmentsByIssue: Object.create(null),
  commentsLoading: new Set(),
};

// Existing UI functions read these names as globals. Accessors keep that UI
// stable while ensuring every mutable value lives in one state object.
const stateAliases = [
  "me", "aiEnabled", "caprMode", "caprSettings", "departments", "supportCategories", "options", "issues", "users", "routes", "accessRequests", "activityEvents",
  "firstLoad", "pending", "hasLoadedIssues", "refreshErrorShown", "refreshTimer",
  "autoRefreshPaused", "issuePage", "issueViewMode", "issueTotal", "queueNewCount", "searchTimer",
  "seen", "commentsOpen", "commentsByIssue", "attachmentsByIssue",
  "commentsLoading",
];
for (const key of stateAliases) {
  Object.defineProperty(window, key, {
    configurable: false,
    enumerable: false,
    get: () => issueDeskState[key],
    set: (value) => { issueDeskState[key] = value; },
  });
}

// These names collide with native Window properties, so keep local aliases.
const open = issueDeskState.openPanels;
const history = issueDeskState.ticketHistory;
window.IssueDeskState = issueDeskState;
