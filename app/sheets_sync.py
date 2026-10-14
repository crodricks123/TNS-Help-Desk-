"""Database-first, retryable Google Sheets reporting synchronization."""
import asyncio
import json
import logging
from datetime import timedelta
from pathlib import Path
from uuid import uuid4
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

import google.auth
from google.auth.transport.requests import AuthorizedSession
from google.oauth2 import service_account
from sqlalchemy import or_, select, update
from sqlalchemy.dialects.postgresql import insert as postgresql_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert

from .config import AUTO_CLOSE_AFTER_HOURS, SHEET_SYNC_RETRY_DELAYS_SECONDS, settings
from .db import SessionLocal
from .models import Issue, IssueAutomationEvent, IssueUpdate, SheetSyncAttempt, SheetSyncJob, utcnow
from .sla import sla_summary

log = logging.getLogger("issuedesk.sheets_sync")

SHEETS_SCOPE = "https://www.googleapis.com/auth/spreadsheets"
API_ROOT = "https://sheets.googleapis.com/v4/spreadsheets"
MASTER_HEADERS = [
    "Ticket ID", "Employee", "Employee Email", "Department", "Problem Category", "Priority",
    "Status", "Manager", "Assignee", "SLA Status", "SLA Response Target Hours",
    "SLA Resolution Target Hours", "Created At UTC", "Updated At UTC",
    "First Response At UTC", "Resolved At UTC", "Response Time Hours",
    "Resolution Time Hours", "Title", "Description", "Manager Update",
    "Comment Count", "Reported Priority", "Priority Assessment", "Priority Override Reason",
    "Closed At UTC", "Auto Close Due At UTC", "Employee ID", "Designation", "Ticket Type",
]
TICKET_COMMENT_HEADERS = [
    "Comment ID", "Ticket ID", "Department", "Author", "Role", "Comment", "Created At UTC",
]
TICKET_HISTORY_HEADERS = [
    "Event ID", "Ticket ID", "Event Type", "Actor", "Event", "Created At UTC",
]
SYNC_LOG_HEADERS = [
    "Sync ID", "Ticket ID", "Department", "Operation", "Target Sheet",
    "Attempt Number", "Timestamp UTC", "Status", "Error Message", "Retry Count",
    "Last Retry UTC", "Resolved At UTC",
]


class SheetsSyncError(RuntimeError):
    pass


def sheets_configured() -> bool:
    has_apps_script_settings = bool(
        settings.google_sheets_apps_script_url or settings.google_sheets_apps_script_token
    )
    if has_apps_script_settings:
        return bool(
            settings.google_sheets_spreadsheet_id
            and settings.google_sheets_apps_script_url
            and settings.google_sheets_apps_script_token
        )
    return bool(
        settings.google_sheets_spreadsheet_id
        and (settings.google_sheets_service_account_file or settings.google_sheets_service_account_json)
    )


def enqueue_issue_sync(db, issue: Issue) -> None:
    """Add/update per-sheet outbox jobs in the caller's ticket transaction."""
    targets = ("Master Tickets", "Ticket Comments", "Ticket History")
    now = utcnow()
    for target in dict.fromkeys(targets):
        job = db.scalar(
            select(SheetSyncJob).where(
                SheetSyncJob.issue_id == issue.id,
                SheetSyncJob.target_sheet == target,
            )
        )
        if job is None:
            job = SheetSyncJob(issue_id=issue.id, target_sheet=target)
            db.add(job)
        else:
            job.version += 1
            job.status = "pending"
            job.attempt_count = 0
            job.next_attempt_at = now
            job.lease_until = None
            job.last_error = ""
            job.updated_at = now
    db.flush()


def enqueue_existing_tickets(db) -> int:
    """Backfill tickets created before the Sheets integration was enabled."""
    added = 0
    for issue in db.scalars(select(Issue).order_by(Issue.id)):
        insert_job = (
            sqlite_insert(SheetSyncJob)
            if db.bind.dialect.name == "sqlite"
            else postgresql_insert(SheetSyncJob)
        )
        for target in ("Master Tickets", "Ticket Comments", "Ticket History"):
            result = db.execute(
                insert_job.values(
                    issue_id=issue.id,
                    target_sheet=target,
                    status="pending",
                    version=1,
                    synced_version=0,
                    attempt_count=0,
                    next_attempt_at=utcnow(),
                    last_error="",
                ).on_conflict_do_nothing(index_elements=["issue_id", "target_sheet"])
            )
            added += result.rowcount or 0
    db.commit()
    return added


def _service_session() -> AuthorizedSession:
    if not settings.google_sheets_spreadsheet_id:
        raise SheetsSyncError("GOOGLE_SHEETS_SPREADSHEET_ID is not configured.")
    if settings.google_sheets_service_account_json:
        try:
            info = json.loads(settings.google_sheets_service_account_json)
        except json.JSONDecodeError as exc:
            raise SheetsSyncError("Google service-account JSON is invalid.") from exc
        credentials = service_account.Credentials.from_service_account_info(
            info, scopes=[SHEETS_SCOPE]
        )
    elif settings.google_sheets_service_account_file:
        credential_path = Path(settings.google_sheets_service_account_file)
        if not credential_path.is_file():
            raise SheetsSyncError("Configured Google service-account file does not exist.")
        credentials = service_account.Credentials.from_service_account_file(
            str(credential_path), scopes=[SHEETS_SCOPE]
        )
    else:
        credentials, _ = google.auth.default(scopes=[SHEETS_SCOPE])
    return AuthorizedSession(credentials)


def _quoted_range(sheet: str, cell_range: str) -> str:
    return f"'{sheet.replace(chr(39), chr(39) * 2)}'!{cell_range}"


def _column_letter(number: int) -> str:
    column = ""
    while number:
        number, remainder = divmod(number - 1, 26)
        column = chr(65 + remainder) + column
    return column


class GoogleSheetsClient:
    def __init__(self):
        self.spreadsheet_id = settings.google_sheets_spreadsheet_id
        self.session = _service_session()
        self._structure_ready = False

    def _request(self, method: str, path: str, *, params=None, body=None):
        response = self.session.request(
            method,
            f"{API_ROOT}/{self.spreadsheet_id}{path}",
            params=params,
            json=body,
            timeout=20,
        )
        if not response.ok:
            detail = response.text[:1000]
            raise SheetsSyncError(
                f"Google Sheets API returned HTTP {response.status_code}: {detail}"
            )
        if response.status_code == 204 or not response.content:
            return {}
        return response.json()

    def ensure_reporting_structure(self) -> None:
        if self._structure_ready:
            return
        response = self._request(
            "GET",
            "",
            params={"fields": "sheets.properties(sheetId,title)"},
        )
        existing = {
            sheet["properties"]["title"]
            for sheet in response.get("sheets", [])
        }
        required = [
            "Master Tickets", "Dashboard Reports", "Sync Log", "Ticket Comments",
            "Ticket History",
        ]
        missing = [title for title in required if title not in existing]
        if missing:
            try:
                self._request(
                    "POST",
                    ":batchUpdate",
                    body={
                        "requests": [
                            {"addSheet": {"properties": {"title": title}}}
                            for title in missing
                        ]
                    },
                )
            except SheetsSyncError:
                # Another web worker may have created the tabs at the same time.
                refreshed = self._request(
                    "GET",
                    "",
                    params={"fields": "sheets.properties(sheetId,title)"},
                )
                refreshed_titles = {
                    sheet["properties"]["title"]
                    for sheet in refreshed.get("sheets", [])
                }
                if not set(required).issubset(refreshed_titles):
                    raise

        self._ensure_headers("Master Tickets", MASTER_HEADERS)
        self._ensure_headers("Sync Log", SYNC_LOG_HEADERS)
        self._ensure_headers("Ticket Comments", TICKET_COMMENT_HEADERS)
        self._ensure_headers("Ticket History", TICKET_HISTORY_HEADERS)
        self._ensure_dashboard()
        self._structure_ready = True

    def _get_values(self, sheet: str, cell_range: str) -> list[list]:
        response = self._request(
            "GET",
            "/values/" + _quoted_range(sheet, cell_range),
        )
        return response.get("values", [])

    def _ensure_headers(self, sheet: str, headers: list[str]) -> None:
        values = self._get_values(sheet, "1:1")
        if not values or not values[0]:
            self._request(
                "PUT",
                "/values/" + _quoted_range(sheet, "A1"),
                params={"valueInputOption": "RAW"},
                body={"values": [headers]},
            )
            return
        actual = values[0]
        if sheet == "Master Tickets" and len(actual) <= len(headers):
            migrated = list(actual)
            aliases = [("Programme", "Department"), ("Request Type", "Problem Category"), ("Category", "Problem Category")]
            for old, new in aliases:
                if old in migrated and new in headers:
                    migrated[migrated.index(old)] = new
            if headers[:len(migrated)] == migrated:
                self._request(
                    "PUT",
                    "/values/" + _quoted_range(sheet, "A1"),
                    params={"valueInputOption": "RAW"},
                    body={"values": [headers]},
                )
                return
        if actual != headers:
            if headers[:len(actual)] == actual:
                self._request(
                    "PUT",
                    "/values/" + _quoted_range(sheet, "A1"),
                    params={"valueInputOption": "RAW"},
                    body={"values": [headers]},
                )
                return
            raise SheetsSyncError(
                f"Worksheet '{sheet}' already has a different header row; "
                "existing spreadsheet content was left unchanged."
            )

    def _ensure_dashboard(self) -> None:
        rows = _dashboard_rows()

        current = self._get_values("Dashboard Reports", "A1:Q")
        has_content = any(value not in ("", None) for row in current for value in row)
        if has_content:
            if (
                len(current) > 1
                and current[0]
                and current[0][0] == rows[0][0]
                and len(current[1]) > 1
                and current[1][0] == "Total Tickets"
                and str(current[1][1]).startswith("=")
            ):
                pass
            else:
                raise SheetsSyncError(
                    "Worksheet 'Dashboard Reports' contains existing content; "
                    "it was not overwritten."
                )
        self._request(
            "PUT",
            "/values/" + _quoted_range("Dashboard Reports", "A1:Q20"),
            params={"valueInputOption": "USER_ENTERED"},
            body={"values": rows},
        )

    def upsert_ticket(self, sheet: str, ticket: dict) -> str:
        values = ticket["sheet_values"]
        return self._upsert_row(sheet, ticket["ref"], values)

    def upsert_comment(self, comment: dict) -> str:
        return self._upsert_row("Ticket Comments", comment["id"], comment["sheet_values"])

    def upsert_history(self, event: dict) -> str:
        return self._upsert_row("Ticket History", event["id"], event["sheet_values"])

    def upsert_sync_log(self, attempt: SheetSyncAttempt, resolved_at) -> str:
        values = [
            attempt.sync_id,
            attempt.ticket_code,
            attempt.programme,
            attempt.operation,
            attempt.target_sheet,
            attempt.attempt_number,
            attempt.attempted_at.isoformat() + "Z",
            attempt.status,
            attempt.error_message,
            max(0, attempt.attempt_number - 1),
            attempt.attempted_at.isoformat() + "Z" if attempt.attempt_number > 1 else "",
            resolved_at.isoformat() + "Z" if resolved_at else "",
        ]
        return self._upsert_row("Sync Log", attempt.sync_id, values)

    def _upsert_row(self, sheet: str, key: str, values: list) -> str:
        rows = self._get_values(sheet, "A2:A")
        row_number = next(
            (index + 2 for index, row in enumerate(rows) if row and row[0] == key),
            None,
        )
        if row_number is None:
            self._request(
                "POST",
                "/values/" + _quoted_range(sheet, "A:AZ") + ":append",
                params={
                    "valueInputOption": "RAW",
                    "insertDataOption": "INSERT_ROWS",
                },
                body={"values": [values]},
            )
            return "INSERT"
        last_column = _column_letter(len(values))
        self._request(
            "PUT",
            "/values/" + _quoted_range(sheet, f"A{row_number}:{last_column}{row_number}"),
            params={"valueInputOption": "RAW"},
            body={"values": [values]},
        )
        return "UPDATE"


def _dashboard_rows() -> list[list]:
    rows = [
        ["TNS Help Desk Dashboard / Reports", "Value", "", "Tickets by Department", "Tickets", "", "Tickets by Problem Category", "Tickets", "", "Tickets by Priority", "Tickets", "", "Tickets by Ticket Admin", "Tickets", "", "Monthly Ticket Trend", "Tickets"],
        ["Total Tickets", "=COUNTA('Master Tickets'!A2:A)"],
        ["Open Tickets", '=COUNTIFS(\'Master Tickets\'!G2:G,"<>Resolved",\'Master Tickets\'!G2:G,"<>Closed",\'Master Tickets\'!A2:A,"<>")'],
        ["In Progress", '=COUNTIF(\'Master Tickets\'!G2:G,"In progress")'],
        ["Waiting", '=COUNTIF(\'Master Tickets\'!G2:G,"Waiting")'],
        ["Resolved", '=COUNTIF(\'Master Tickets\'!G2:G,"Resolved")'],
        ["Critical Tickets", '=COUNTIF(\'Master Tickets\'!F2:F,"Critical")'],
        ["High Priority Tickets", '=COUNTIF(\'Master Tickets\'!F2:F,"High")'],
        ["SLA At Risk", '=COUNTIF(\'Master Tickets\'!J2:J,"At Risk")'],
        ["SLA Breached", '=COUNTIF(\'Master Tickets\'!J2:J,"Breached")'],
        ["SLA Compliance %", '=IFERROR((COUNTIFS(\'Master Tickets\'!G2:G,"Resolved",\'Master Tickets\'!J2:J,"Within SLA")+COUNTIFS(\'Master Tickets\'!G2:G,"Closed",\'Master Tickets\'!J2:J,"Within SLA"))/(COUNTIF(\'Master Tickets\'!G2:G,"Resolved")+COUNTIF(\'Master Tickets\'!G2:G,"Closed")),0)'],
        ["Average Response Time (hours)", "=IFERROR(AVERAGE('Master Tickets'!Q2:Q),0)"],
        ["Average Resolution Time (hours)", "=IFERROR(AVERAGE('Master Tickets'!R2:R),0)"],
        ["Tickets with Comments", '=COUNTIF(\'Master Tickets\'!V2:V,">0")'],
        ["Closed Tickets", '=COUNTIF(\'Master Tickets\'!G2:G,"Closed")'],
    ]
    for row in rows:
        row.extend([""] * (17 - len(row)))
    rows[1][3:5] = ["Admin", '=COUNTIF(\'Master Tickets\'!D2:D,"Admin")']
    rows[2][3:5] = ["Finance", '=COUNTIF(\'Master Tickets\'!D2:D,"Finance")']
    rows[3][3:5] = ["Procurement", '=COUNTIF(\'Master Tickets\'!D2:D,"Procurement")']
    rows[4][3:5] = ["HR", '=COUNTIF(\'Master Tickets\'!D2:D,"HR")']
    rows[5][3:5] = ["Facilities", '=COUNTIF(\'Master Tickets\'!D2:D,"Facilities")']
    categories = (
        "Hardware", "Software", "Network or internet", "Account or login",
        "Printer or projector", "Facilities", "Process or policy", "Other",
    )
    priorities = ("Critical", "High", "Normal", "Low")
    for offset, category in enumerate(categories, start=1):
        rows[offset][6:8] = [category, f'=COUNTIF(\'Master Tickets\'!E2:E,"{category}")']
    for offset, priority in enumerate(priorities, start=1):
        rows[offset][9:11] = [priority, f'=COUNTIF(\'Master Tickets\'!F2:F,"{priority}")']
    rows[1][12] = '=QUERY(\'Master Tickets\'!H1:H,"select H,count(H) where H is not null group by H label count(H) \'Tickets\'",1)'
    rows[1][15] = '=QUERY({ARRAYFORMULA(IF(\'Master Tickets\'!M2:M="",,TEXT(\'Master Tickets\'!M2:M,"yyyy-mm")))}, "select Col1,count(Col1) where Col1 is not null group by Col1 label count(Col1) \'Tickets\'",0)'
    return rows


class AppsScriptSheetsClient:
    """Google Sheets bridge that delegates writes to a token-protected Apps Script."""

    def __init__(self):
        self.spreadsheet_id = settings.google_sheets_spreadsheet_id
        self.url = settings.google_sheets_apps_script_url
        self.token = settings.google_sheets_apps_script_token
        self._structure_ready = False
        if not self.spreadsheet_id:
            raise SheetsSyncError("GOOGLE_SHEETS_SPREADSHEET_ID is not configured.")
        if not self.url or not self.token:
            raise SheetsSyncError(
                "Both GOOGLE_SHEETS_APPS_SCRIPT_URL and GOOGLE_SHEETS_APPS_SCRIPT_TOKEN are required."
            )

    def _call(self, action: str, **data):
        payload = json.dumps(
            {"token": self.token, "spreadsheetId": self.spreadsheet_id, "action": action, **data}
        ).encode("utf-8")
        request = Request(
            self.url,
            data=payload,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urlopen(request, timeout=30) as response:
                result = json.loads(response.read().decode("utf-8"))
        except HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="replace")[:1000]
            raise SheetsSyncError(f"Apps Script returned HTTP {exc.code}: {detail}") from exc
        except URLError as exc:
            raise SheetsSyncError(f"Could not reach the Apps Script endpoint: {exc.reason}") from exc
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise SheetsSyncError("Apps Script returned an invalid JSON response.") from exc
        if not isinstance(result, dict) or not result.get("ok"):
            error = result.get("error", "Unknown Apps Script error.") if isinstance(result, dict) else "Invalid response."
            raise SheetsSyncError(f"Apps Script rejected the sync request: {error}")
        return result

    def ensure_reporting_structure(self) -> None:
        if self._structure_ready:
            return
        self._call(
            "setup",
            sheets=[
                {"title": title, "headers": headers}
                for title, headers in (
                    ("Master Tickets", MASTER_HEADERS),
                    ("Sync Log", SYNC_LOG_HEADERS),
                    ("Ticket Comments", TICKET_COMMENT_HEADERS),
                    ("Ticket History", TICKET_HISTORY_HEADERS),
                )
            ],
            dashboardRows=_dashboard_rows(),
        )
        self._structure_ready = True

    def upsert_ticket(self, sheet: str, ticket: dict) -> str:
        return self._upsert(sheet, ticket["ref"], ticket["sheet_values"])

    def upsert_comment(self, comment: dict) -> str:
        return self._upsert("Ticket Comments", comment["id"], comment["sheet_values"])

    def upsert_history(self, event: dict) -> str:
        return self._upsert("Ticket History", event["id"], event["sheet_values"])

    def upsert_sync_log(self, attempt: SheetSyncAttempt, resolved_at) -> str:
        values = [
            attempt.sync_id,
            attempt.ticket_code,
            attempt.programme,
            attempt.operation,
            attempt.target_sheet,
            attempt.attempt_number,
            attempt.attempted_at.isoformat() + "Z",
            attempt.status,
            attempt.error_message,
            max(0, attempt.attempt_number - 1),
            attempt.attempted_at.isoformat() + "Z" if attempt.attempt_number > 1 else "",
            resolved_at.isoformat() + "Z" if resolved_at else "",
        ]
        return self._upsert("Sync Log", attempt.sync_id, values)

    def _upsert(self, sheet: str, key: str, values: list) -> str:
        result = self._call("upsert", sheet=sheet, key=key, values=values)
        return result["operation"]


def _sheets_client():
    if settings.google_sheets_apps_script_url or settings.google_sheets_apps_script_token:
        return AppsScriptSheetsClient()
    return GoogleSheetsClient()


def _iso(moment):
    return moment.isoformat() + "Z" if moment else ""


def _ticket_sheet_values(issue: Issue) -> list:
    sla = sla_summary(issue)
    auto_close_at = (
        issue.resolved_at + timedelta(hours=AUTO_CLOSE_AFTER_HOURS[issue.priority])
        if issue.resolved_at and issue.status == "resolved"
        else None
    )
    return [
        issue.ticket_code,
        issue.requester_name or issue.raised_by.name,
        issue.requester_email or issue.raised_by.email,
        issue.department.name,
        issue.category,
        issue.priority.title(),
        {"new": "New", "in_progress": "In progress", "waiting": "Waiting", "resolved": "Resolved", "closed": "Closed"}[issue.status],
        issue.assigned_manager.name if issue.assigned_manager else "",
        issue.assignee,
        sla["sla_status"],
        sla["response_target_hours"],
        sla["resolution_target_hours"],
        _iso(issue.created_at),
        _iso(issue.updated_at),
        _iso(issue.first_response_at),
        _iso(issue.resolved_at),
        sla["response_time_hours"] if sla["response_time_hours"] is not None else "",
        sla["resolution_time_hours"] if sla["resolution_time_hours"] is not None else "",
        issue.title,
        issue.description,
        issue.admin_note,
        len(issue.comments),
        issue.priority_reported.title(),
        issue.priority_reason,
        issue.priority_override_reason,
        _iso(issue.closed_at),
        _iso(auto_close_at),
        issue.requester_employee_id or issue.raised_by.employee_id or "",
        issue.requester_designation or issue.raised_by.designation or "",
        "Service request" if issue.ticket_type == "service_request" else "Incident",
    ]


def _comment_sheet_values(comment, issue: Issue) -> dict:
    comment_id = f"{issue.ticket_code}-{comment.id}"
    values = [
        comment_id,
        issue.ticket_code,
        issue.department.name,
        comment.author.name,
        comment.author.role.title(),
        comment.body,
        _iso(comment.created_at),
    ]
    return {"id": comment_id, "sheet_values": values}


def _history_sheet_values(issue: Issue) -> list[dict]:
    rows = [
        {
            "id": f"{issue.ticket_code}-update-{item.id}",
            "sheet_values": [
                f"{issue.ticket_code}-update-{item.id}",
                issue.ticket_code,
                "Ticket update",
                item.changed_by.name,
                item.summary,
                _iso(item.created_at),
            ],
        }
        for item in issue.updates
    ]
    rows.extend(
        {
            "id": f"{issue.ticket_code}-automation-{event.id}",
            "sheet_values": [
                f"{issue.ticket_code}-automation-{event.id}",
                issue.ticket_code,
                event.event_type,
                "System",
                event.summary,
                _iso(event.created_at),
            ],
        }
        for event in issue.automation_events
    )
    return rows


def _claim_job(job_id: int):
    now = utcnow()
    with SessionLocal() as db:
        job = db.get(SheetSyncJob, job_id)
        if job is None or job.status in {"synced", "needs_attention"}:
            return None
        if job.status == "processing" and job.lease_until and job.lease_until > now:
            return None
        if job.status != "processing" and job.next_attempt_at > now:
            return None
        result = db.execute(
            update(SheetSyncJob)
            .where(
                SheetSyncJob.id == job.id,
                SheetSyncJob.version == job.version,
                or_(
                    SheetSyncJob.status != "processing",
                    SheetSyncJob.lease_until.is_(None),
                    SheetSyncJob.lease_until <= now,
                ),
            )
            .values(
                status="processing",
                attempt_count=SheetSyncJob.attempt_count + 1,
                last_attempt_at=now,
                lease_until=now + timedelta(seconds=90),
                updated_at=now,
            )
        )
        if result.rowcount != 1:
            db.rollback()
            return None
        db.refresh(job)
        issue = db.get(Issue, job.issue_id)
        if issue is None:
            job.status = "needs_attention"
            job.last_error = "Ticket no longer exists."
            job.lease_until = None
            db.commit()
            return None
        attempt = SheetSyncAttempt(
            sync_id=uuid4().hex,
            job_id=job.id,
            ticket_code=issue.ticket_code,
            programme=issue.department.name,
            target_sheet=job.target_sheet,
            attempt_number=job.attempt_count,
            attempted_at=now,
            status="PENDING",
        )
        db.add(attempt)
        db.commit()
        return {
            "job_id": job.id,
            "issue_id": issue.id,
            "version": job.version,
            "attempt_id": attempt.id,
            "attempt_number": job.attempt_count,
            "target_sheet": job.target_sheet,
            "ticket_code": issue.ticket_code,
        }


def _record_result(claim: dict, *, operation="", error="") -> None:
    now = utcnow()
    with SessionLocal() as db:
        job = db.get(SheetSyncJob, claim["job_id"])
        attempt = db.get(SheetSyncAttempt, claim["attempt_id"])
        if job is None or attempt is None:
            return
        attempt.operation = operation or "UPSERT"
        attempt.status = "FAILED" if error else "SUCCESS"
        attempt.error_message = error[:2000]
        if not error:
            attempt.completed_at = now
            job.last_error = ""
            job.synced_version = claim["version"]
            if job.version == claim["version"]:
                job.status = "synced"
            else:
                job.status = "pending"
                job.next_attempt_at = now
        else:
            attempt.completed_at = now
            job.last_error = error[:2000]
            delays = SHEET_SYNC_RETRY_DELAYS_SECONDS
            if job.version != claim["version"]:
                job.status = "pending"
                job.next_attempt_at = now
                job.last_error = ""
            elif job.attempt_count >= settings.google_sheets_max_attempts:
                job.status = "needs_attention"
            else:
                delay_index = min(max(job.attempt_count - 1, 0), len(delays) - 1)
                job.status = "pending"
                job.next_attempt_at = now + timedelta(seconds=delays[delay_index])
        job.lease_until = None
        job.updated_at = now
        db.commit()


def _process_job(job_id: int, client: GoogleSheetsClient) -> None:
    claim = _claim_job(job_id)
    if not claim:
        return
    try:
        with SessionLocal() as db:
            issue = db.get(Issue, claim["issue_id"])
            if issue is None:
                raise SheetsSyncError("Ticket no longer exists.")
            ticket = {
                "ref": issue.ticket_code,
                "sheet_values": _ticket_sheet_values(issue),
            }
        client.ensure_reporting_structure()
        if claim["target_sheet"] == "Ticket Comments":
            with SessionLocal() as db:
                issue = db.get(Issue, claim["issue_id"])
                comments = list(issue.comments) if issue else []
                values = [_comment_sheet_values(comment, issue) for comment in comments]
            for comment in values:
                client.upsert_comment(comment)
            action = "UPSERT" if values else "NOOP"
        elif claim["target_sheet"] == "Ticket History":
            with SessionLocal() as db:
                issue = db.get(Issue, claim["issue_id"])
                values = _history_sheet_values(issue) if issue else []
            for event in values:
                client.upsert_history(event)
            action = "UPSERT" if values else "NOOP"
        else:
            # Legacy programme tabs are consolidated into the shared master sheet.
            action = client.upsert_ticket("Master Tickets", ticket)
        _record_result(claim, operation=action)
    except Exception as exc:
        log.exception(
            "Spreadsheet sync failed for ticket %s, target %s, attempt %s",
            claim["ticket_code"],
            claim["target_sheet"],
            claim["attempt_number"],
        )
        _record_result(claim, error=str(exc))


def _flush_sync_log(client: GoogleSheetsClient) -> None:
    with SessionLocal() as db:
        attempts = list(
            db.scalars(
                select(SheetSyncAttempt)
                .where(SheetSyncAttempt.sheet_logged_at.is_(None))
                .order_by(SheetSyncAttempt.id)
                .limit(25)
            )
        )
        payloads = [
            (attempt.id, attempt, attempt.completed_at)
            for attempt in attempts
        ]
    for attempt_id, attempt, completed_at in payloads:
        try:
            client.ensure_reporting_structure()
            client.upsert_sync_log(attempt, completed_at)
            with SessionLocal() as db:
                row = db.get(SheetSyncAttempt, attempt_id)
                if row and row.sheet_logged_at is None:
                    row.sheet_logged_at = utcnow()
                    db.commit()
        except Exception:
            log.exception("Could not publish spreadsheet sync log %s", attempt.sync_id)
            break


def process_pending_once() -> int:
    """Process a bounded batch; separate steps keep external calls outside DB transactions."""
    if not sheets_configured():
        return 0
    with SessionLocal() as db:
        job_ids = list(
            db.scalars(
                select(SheetSyncJob.id)
                .where(
                    SheetSyncJob.status.in_(("pending", "processing")),
                    or_(
                        SheetSyncJob.status == "processing",
                        SheetSyncJob.next_attempt_at <= utcnow(),
                    ),
                )
                .order_by(SheetSyncJob.next_attempt_at, SheetSyncJob.id)
                .limit(10)
            )
        )
    if not job_ids:
        client = _sheets_client()
        _flush_sync_log(client)
        return 0
    client = _sheets_client()
    for job_id in job_ids:
        _process_job(job_id, client)
    _flush_sync_log(client)
    return len(job_ids)


async def run_sync_worker() -> None:
    """Background worker; persisted jobs survive app restarts and temporary outages."""
    while True:
        try:
            if sheets_configured():
                await asyncio.to_thread(process_pending_once)
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("Google Sheets sync worker cycle failed")
        await asyncio.sleep(settings.google_sheets_sync_interval)


def retry_attention_jobs(db) -> int:
    now = utcnow()
    result = db.execute(
        update(SheetSyncJob)
        .where(SheetSyncJob.status == "needs_attention")
        .values(
            status="pending",
            attempt_count=0,
            next_attempt_at=now,
            lease_until=None,
            last_error="",
            updated_at=now,
            version=SheetSyncJob.version + 1,
        )
    )
    db.commit()
    return result.rowcount or 0
