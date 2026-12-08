"use strict";
const { api } = window.IssueDeskApi;
const form = document.getElementById("access-form");
const role = document.getElementById("role");
const programme = document.getElementById("programme");
function updateRoleFields() {
  const employee = ["employee", "supervisor", "director"].includes(role.value);
  const needsProgramme = ["employee", "manager", "supervisor"].includes(role.value);
  document.getElementById("employee-fields").hidden = !employee;
  document.getElementById("employee-id").required = employee;
  document.getElementById("designation").required = employee;
  programme.required = needsProgramme;
}
role.addEventListener("change", updateRoleFields);
updateRoleFields();
api("/api/auth/departments").then((items) => items.forEach((item) => {
  const option = document.createElement("option"); option.value = item.name; option.textContent = item.name; programme.append(option);
})).catch(() => {});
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
      requested_department: data.get("programme") || "", employee_id: data.get("employee_id") || "",
      designation: data.get("designation") || "", message: data.get("message") || "",
    }});
    form.hidden = true; status.textContent = result.message;
  } catch (ex) { status.textContent = ""; error.textContent = ex.message || "Request could not be sent."; }
  finally { button.disabled = false; }
});
