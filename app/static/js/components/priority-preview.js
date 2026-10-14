"use strict";

/** Encapsulates priority-preview UI state and API interactions. */
window.PriorityPreview = Object.freeze({
  create(api) {
    let requestVersion = 0;
    let debounceTimer = null;
    const $ = (id) => document.getElementById(id);
    const labels = { low: "Low", normal: "Normal", high: "High", critical: "Critical" };

    async function refresh() {
      const title = $("f-title").value.trim();
      const description = $("f-desc").value.trim();
      if (title.length < 3 || description.length < 10) {
        requestVersion += 1;
        $("priority-guidance").textContent = "Priority is assessed locally from the issue details; a manager can review it.";
        return;
      }
      const version = ++requestVersion;
      try {
        const result = await api("/priority/suggest", {
          method: "POST",
          body: {
            title,
            description,
            category: $("f-cat").value || "Other",
            priority: $("f-pri").value || "normal",
          },
        });
        if (version !== requestVersion) return;
        $("priority-guidance").textContent =
          `System assessment: ${labels[result.priority] || result.priority}. ${result.reason} Your reported selection is kept for comparison; the assigned Ticket Admin can override it with a reason.`;
      } catch (error) {
        if (version === requestVersion) $("priority-guidance").textContent = error.message;
      }
    }

    for (const id of ["f-title", "f-desc"]) {
      $(id).addEventListener("input", () => {
        requestVersion += 1;
        if (debounceTimer) clearTimeout(debounceTimer);
        debounceTimer = setTimeout(refresh, 350);
      });
    }
    $("f-pri").addEventListener("change", refresh);
    return Object.freeze({ refresh });
  },
});
