(() => {
  const articles = [
    { title: "Sign-in and password help", tags: "login sign in password reset", body: "Sign in with your approved work email and password. Use Forgot password to request a one-time reset link. A System Admin reviews account access requests." },
    { title: "Raise a clear support ticket", tags: "create ticket incident request issue", body: "Choose the closest problem category. Include the affected service, what you expected, what happened, when it started and who is affected. Requester details come from your approved account profile." },
    { title: "Track a ticket and its status", tags: "status new progress waiting resolved closed lifecycle", body: "New means received. In Progress means support is working on it. Waiting for Requester means more information is needed. Resolved means a fix or answer was provided. Closed tickets remain in ticket history." },
    { title: "Add information or an attachment", tags: "comment conversation file attachment pdf image", body: "Use the ticket conversation to add information or a supported attachment. The current app accepts PDF, common images, text, CSV, DOCX and XLSX files, up to 5 MB each and 10 files per ticket. Do not attach passwords or highly sensitive information." },
    { title: "Request access to the help desk", tags: "access registration account approval", body: "Submit an access request with your work email. A System Admin reviews the request and assigns the appropriate role and department before access is active." },
    { title: "Understand routing and urgency", tags: "routing ticket admin priority urgent deadline sla category", body: "Tickets route by problem category. Active Ticket Admin candidates are ranked using category skills, availability, open capacity, workload and urgency. The ticket keeps a plain-language routing explanation. SLA hour targets are provisional." },
  ];
  const form = document.getElementById("public-help-form");
  const input = document.getElementById("public-help-query");
  const results = document.getElementById("public-help-results");
  const count = document.getElementById("public-help-count");
  const clear = document.getElementById("public-help-clear");
  if (!form || !input || !results || !count || !clear) return;
  const feedback = new Map();

  function render() {
    const query = input.value.trim().toLocaleLowerCase();
    if (!query) {
      clear.hidden = true;
      count.textContent = "Search the help articles or choose a common topic.";
      results.innerHTML = `<div class="public-help-empty"><h2>Start with a search</h2><p>Choose a topic to search the guidance currently available.</p><div class="help-topic-actions"><button class="text-link" type="button" data-help-topic="password">Password and sign-in</button><button class="text-link" type="button" data-help-topic="raise ticket">Raise a ticket</button><button class="text-link" type="button" data-help-topic="ticket status">Ticket status</button><button class="text-link" type="button" data-help-topic="routing">Ticket routing</button></div></div>`;
      return;
    }
    const matches = articles.filter((article) => `${article.title} ${article.tags} ${article.body}`.toLocaleLowerCase().includes(query));
    clear.hidden = !query;
    count.textContent = `${matches.length} ${matches.length === 1 ? "help article" : "help articles"} found`;
    if (!matches.length) {
      results.innerHTML = `<div class="public-help-empty"><h2>No matching article</h2><p>Try a different phrase, or sign in to raise a ticket.</p><a class="btn primary" href="/login.html">Raise a ticket</a></div>`;
      return;
    }
    results.innerHTML = matches.map((article) => {
      const value = feedback.get(article.title) || "";
      const response = value ? `<p class="help-feedback-status" role="status">Demo feedback recorded for this page only.</p>` : "";
      return `<article class="public-help-article"><span class="draft-article-tag">Draft content · sample article</span><h2>${escapeHtml(article.title)}</h2><p>${escapeHtml(article.body)}</p><div class="article-feedback" aria-label="Rate this sample article"><span>Was this helpful?</span><button type="button" data-feedback-article="${escapeHtml(article.title)}" data-feedback-value="yes" aria-pressed="${value === "yes"}">Helpful</button><button type="button" data-feedback-article="${escapeHtml(article.title)}" data-feedback-value="no" aria-pressed="${value === "no"}">Not helpful</button></div>${response}<a href="/login.html">Still need help? Sign in to raise a ticket</a></article>`;
    }).join("");
  }
  function escapeHtml(value) {
    return value.replace(/[&<>"']/g, (character) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[character]);
  }
  form.addEventListener("submit", (event) => { event.preventDefault(); render(); });
  input.addEventListener("input", render);
  clear.addEventListener("click", () => { input.value = ""; render(); input.focus(); });
  results.addEventListener("click", (event) => {
    const topic = event.target.closest("[data-help-topic]");
    if (topic) {
      input.value = topic.dataset.helpTopic;
      render();
      input.focus();
      return;
    }
    const button = event.target.closest("[data-feedback-article]");
    if (button) {
      feedback.set(button.dataset.feedbackArticle, button.dataset.feedbackValue);
      render();
      results.querySelector(`[data-feedback-article="${CSS.escape(button.dataset.feedbackArticle)}"][data-feedback-value="${button.dataset.feedbackValue}"]`)?.focus();
    }
  });
  render();
})();
