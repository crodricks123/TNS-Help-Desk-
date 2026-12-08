"""Staging-only mixed employee queue and ticket-intake load profile.

Set ISSUEDESK_TEST_ACCOUNTS to a JSON array of disposable employee credentials.
Ticket creation is enabled, so run this only against a disposable staging DB.
"""
import itertools
import json
import os
import random
import threading

from locust import HttpUser, between, task
from locust.exception import StopUser


_account_lock = threading.Lock()
_account_counter = itertools.count()


def _test_accounts():
    raw = os.environ.get("ISSUEDESK_TEST_ACCOUNTS", "")
    try:
        accounts = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise RuntimeError("ISSUEDESK_TEST_ACCOUNTS must be a JSON array.") from exc
    if not isinstance(accounts, list) or not accounts:
        raise RuntimeError("Add at least one disposable employee login to ISSUEDESK_TEST_ACCOUNTS.")
    if any(not isinstance(item, dict) or not item.get("email") or not item.get("password") for item in accounts):
        raise RuntimeError("Each load-test account needs email and password fields.")
    return accounts


class EmployeeHelpDeskUser(HttpUser):
    wait_time = between(1, 3)

    def on_start(self):
        accounts = _test_accounts()
        with _account_lock:
            account = accounts[next(_account_counter) % len(accounts)]

        self.client.get("/login.html", name="GET login page")
        csrf = self.client.cookies.get("tns_csrf")
        if not csrf:
            raise StopUser("Login page did not set the CSRF cookie.")
        login = self.client.post(
            "/api/auth/login",
            json={"email": account["email"], "password": account["password"]},
            headers={"X-CSRF-Token": csrf},
            name="POST login",
        )
        if login.status_code != 200:
            raise StopUser(f"Test account failed to sign in (HTTP {login.status_code}).")

        self.csrf = self.client.cookies.get("tns_csrf")
        self.headers = {"X-CSRF-Token": self.csrf}
        me_response = self.client.get("/api/me", name="GET profile")
        options_response = self.client.get("/api/options", name="GET ticket options")
        if me_response.status_code != 200 or options_response.status_code != 200:
            raise StopUser("Could not load profile or ticket options.")
        self.profile = me_response.json()
        categories = options_response.json().get("categories", [])
        if not self.profile.get("department_id") or not categories:
            raise StopUser("Test employee needs an assigned department and active ticket category.")
        self.category = categories[0]

    @task(8)
    def browse_queue(self):
        self.client.get(
            "/api/issues?status=all&page=1&page_size=25",
            name="GET employee ticket queue",
        )

    @task(2)
    def raise_ticket(self):
        self.client.post(
            "/api/issues",
            headers=self.headers,
            json={
                "title": f"Load test {random.randrange(1_000_000_000)}",
                "description": "Disposable staging load test ticket to measure employee intake throughput.",
                "ticket_type": "incident",
                "category": self.category,
                "priority": "normal",
                "department_id": self.profile["department_id"],
            },
            name="POST create ticket",
        )
