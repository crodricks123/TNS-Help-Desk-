(() => {
  const lifecycle = ["New", "In Progress", "Waiting for Requester", "Resolved", "Closed"];
  const status = document.getElementById("demo-status");
  const steps = [...document.querySelectorAll("#demo-steps li")];
  const next = document.getElementById("demo-next");
  const back = document.getElementById("demo-back");
  const reset = document.getElementById("demo-reset");
  if (!status || !next || !back || !reset) return;
  let active = 0;

  function render() {
    status.textContent = lifecycle[active];
    steps.forEach((step, index) => {
      step.classList.toggle("is-current", index === active);
      step.classList.toggle("is-complete", index < active);
      if (index === active) step.setAttribute("aria-current", "step");
      else step.removeAttribute("aria-current");
    });
    back.disabled = active === 0;
    next.disabled = active === lifecycle.length - 1;
    next.textContent = active === lifecycle.length - 1 ? "Example complete" : "Show next step";
  }

  next.addEventListener("click", () => { active = Math.min(active + 1, lifecycle.length - 1); render(); });
  back.addEventListener("click", () => { active = Math.max(active - 1, 0); render(); });
  reset.addEventListener("click", () => { active = 0; render(); });
  render();
})();
