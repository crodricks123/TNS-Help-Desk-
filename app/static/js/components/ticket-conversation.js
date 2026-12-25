"use strict";

/** Display-only ticket conversation and audit-history fragments. */
window.TicketConversation = Object.freeze({
  comments(id) {
    if (commentsLoading.has(id) && !commentsByIssue[id]) return `<p class="hint">Loading comments…</p>`;
    const items = commentsByIssue[id];
    if (!items) return `<p class="hint">Loading comments…</p>`;
    if (!items.length) return `<p class="hint">No comments yet. Start the conversation.</p>`;
    const roleNames = { admin: "System Admin", employee: "Standard access", manager: "Ticket Admin", supervisor: "Manager", director: "Director" };
    return `<ol class="comment-list">${items.map((item) => `<li class="comment-item">
      <div class="comment-meta"><strong>${esc(item.author)}</strong><span>Employee · ${esc(roleNames[item.role] || item.role)}${item.is_internal ? " · Internal note" : ""}</span><time datetime="${esc(item.created_at)}">${ago(item.created_at)}</time></div>
      <p>${esc(item.body)}</p>
    </li>`).join("")}</ol>`;
  },

  history(issue) {
    const items = history[issue.id];
    if (!items) return `<p class="hint">Loading history</p>`;
    if (!items.length) return `<p class="hint">No changes yet.</p>`;
    return `<ul class="history">${items.map((item) => `<li>${esc(item.summary)} by ${esc(item.by)}, ${ago(item.at)}</li>`).join("")}</ul>`;
  },
});
