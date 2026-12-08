from datetime import datetime, timedelta, timezone
from io import BytesIO
from zipfile import ZipFile

from app.db import SessionLocal
from app.models import Department, Issue, User, utcnow
from app.reporting import csv_bytes, xlsx_bytes
from .conftest import ADMIN, as_user


def test_reports_are_role_gated_and_match_filtered_ticket_queue(client):
    created = client.post("/api/issues", headers=as_user("employee@example.org"), json={
        "title": "Quarterly report access", "description": "Finance cannot open the quarterly reporting portal.",
        "category": "Account or login", "priority": "normal",
    })
    assert created.status_code == 201, created.text
    params = "period=this_week&status=all&category=Account+or+login"
    reports = client.get("/api/reports?" + params, headers=ADMIN)
    ticket_day = created.json()["created_at"][:10]
    queue = client.get(f"/api/issues?status=all&category=Account+or+login&page=1&page_size=100&date_from={ticket_day}&date_to={ticket_day}", headers=ADMIN)
    assert reports.status_code == 200, reports.text
    assert reports.json()["total_raised"] == queue.json()["total"]
    assert reports.json()["timezone"] == "Asia/Calcutta"
    assert reports.json()["week_definition"] == "Monday to Sunday"

    employee = client.get("/api/reports?" + params, headers=as_user("employee@example.org"))
    assert employee.status_code == 403
    assert "integration_status" in reports.json()


def test_reports_use_creation_and_resolution_event_dates_independently(client):
    created = client.post("/api/issues", headers=as_user("employee@example.org"), json={
        "title": "Resolved period boundary", "description": "This ticket is created before the selected report window.",
        "category": "Account or login", "priority": "normal",
    })
    assert created.status_code == 201, created.text
    now = utcnow()
    with SessionLocal() as db:
        issue = db.get(Issue, created.json()["id"])
        issue.created_at = now - timedelta(days=40)
        issue.status = "resolved"
        issue.resolved_at = now
        issue.first_response_at = now
        db.commit()
    report = client.get("/api/reports?period=this_week&status=all", headers=ADMIN)
    assert report.status_code == 200, report.text
    assert report.json()["total_raised"] == 0
    assert report.json()["total_resolved"] == 1


def test_reports_csv_xlsx_exports_and_integration_scope(client):
    csv = client.get("/api/reports/export.csv?report=raised&period=this_week", headers=ADMIN)
    assert csv.status_code == 200
    assert csv.headers["content-type"].startswith("text/csv")
    workbook = client.get("/api/reports/export.xlsx?period=this_week", headers=ADMIN)
    assert workbook.status_code == 200
    assert workbook.content.startswith(b"PK")
    with ZipFile(BytesIO(workbook.content)) as archive:
        assert "xl/workbook.xml" in archive.namelist()
        assert b"Integrations" in archive.read("xl/workbook.xml")

    with SessionLocal() as db:
        finance = db.query(Department).filter_by(name="Finance").one()
        db.add(User(email="report-supervisor@example.org", name="Report Supervisor", role="supervisor", department_id=finance.id))
        db.commit()
    supervisor = client.get("/api/reports?period=this_week", headers=as_user("report-supervisor@example.org"))
    assert supervisor.status_code == 200, supervisor.text
    assert "integration_status" not in supervisor.json()
    forbidden = client.get("/api/reports/export.csv?report=integrations&period=this_week", headers=as_user("report-supervisor@example.org"))
    assert forbidden.status_code == 403


def test_report_spreadsheet_exports_neutralize_formula_text():
    report = {
        "period": "custom", "start_date": "2026-10-01", "end_date": "2026-10-02",
        "timezone": "Asia/Calcutta", "week_definition": "Monday to Sunday",
        "generated_at": datetime.now(timezone.utc).isoformat(), "total_raised": 1, "total_resolved": 0,
        "raised_by_day": [{"date": "2026-10-01", "count": 1}], "resolved_by_day": [],
        "raised_by_department": [], "raised_by_category": [],
        "raised_by_priority": [], "raised_by_type": [], "resolved_by_ticket_admin": [],
        "workload_by_ticket_admin": [{"ticket_admin": "=HYPERLINK(1)", "open": 1, "capacity": 5, "category_skills": []}], "unassigned_open": 1, "reassignments": [],
        "deadline_performance": {"on_track": 0, "at_risk": 1, "missed": 0},
    }
    csv = csv_bytes(report, "workload").decode("utf-8-sig")
    assert "'=HYPERLINK(1)" in csv
    with ZipFile(BytesIO(xlsx_bytes(report))) as archive:
        all_sheets = b"".join(archive.read(name) for name in archive.namelist() if name.endswith(".xml"))
    assert b"'=HYPERLINK(1)" in all_sheets
