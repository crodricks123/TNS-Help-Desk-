"use strict";
const { api } = window.IssueDeskApi;
const form = document.getElementById("access-form");
const role = document.getElementById("role");
function updateRoleFields() {
  document.getElementById("employee-fields").hidden = false;
  document.getElementById("employee-id").required = true;
  document.getElementById("designation").required = true;
}
role.addEventListener("change", updateRoleFields);
updateRoleFields();
form.addEventListener("submit", async (event) => {
  event.preventDefault();
  const error = document.getElementById("error");
  const status = document.getElementById("status");
  error.textContent = ""; status.textContent = "";
  if (!form.reportValidity()) return;
  const data = new FormData(form);
  const button = form.querySelector('button[type="submit"]'); button.disabled = true;
  status.textContent = "Sending request for administrator review…";
  try {
    const result = await api("/api/access-requests", { method: "POST", body: {
      name: data.get("name"), email: data.get("email"), requested_role: data.get("role"),
      employee_id: data.get("employee_id") || "",
      designation: data.get("designation") || "", message: data.get("message") || "",
    }});
    form.hidden = true; status.textContent = result.message;
  } catch (ex) { status.textContent = ""; error.textContent = ex.message || "Request could not be sent."; }
  finally { button.disabled = false; }
});
