"""Read-only, database-backed operational reports and safe spreadsheet exports."""
import csv
import io
import json
import re
import unicodedata
import zipfile
from collections import Counter, defaultdict
from datetime import UTC, date, datetime, time, timedelta
from types import SimpleNamespace
from xml.etree.ElementTree import Element, SubElement, tostring
from zoneinfo import ZoneInfo

from sqlalchemy import select, text

from .models import AuditEvent, User
from .permissions import ROLE_LABELS
from .sla import sla_summary

REPORT_TZ = ZoneInfo("Asia/Calcutta")
PERIODS = {"this_week", "last_week", "this_month", "last_month", "custom"}
REPORTS = ("raised", "resolved", "workload", "deadlines")

def period_bounds(period: str, start_date: str | None, end_date: str | None, now: datetime | None = None):
    if period not in PERIODS:
        raise ValueError("Choose a supported report period.")
    local_now = (now or datetime.now(UTC)).astimezone(REPORT_TZ)
    today = local_now.date()
    if period == "this_week":
        start = today - timedelta(days=today.weekday())
        end = start + timedelta(days=6)
    elif period == "last_week":
        end = today - timedelta(days=today.weekday() + 1)
        start = end - timedelta(days=6)
    elif period == "this_month":
        start = today.replace(day=1)
        next_month = (start.replace(day=28) + timedelta(days=4)).replace(day=1)
        end = next_month - timedelta(days=1)
    elif period == "last_month":
        this_month = today.replace(day=1)
        end = this_month - timedelta(days=1)
        start = end.replace(day=1)
    else:
        try:
            start = date.fromisoformat(start_date or "")
            end = date.fromisoformat(end_date or "")
        except ValueError as exc:
            raise ValueError("Enter a valid custom start and end date.") from exc
        if start > end:
            raise ValueError("Custom start date must be on or before end date.")
    start_local = datetime.combine(start, time.min, REPORT_TZ)
    end_local = datetime.combine(end + timedelta(days=1), time.min, REPORT_TZ)
    return start, end, start_local.astimezone(UTC).replace(tzinfo=None), end_local.astimezone(UTC).replace(tzinfo=None)


def _safe(value):
    value = "" if value is None else str(value)
    if re.match(r"^\s*[=+@-]", value):
        return "'" + value
    return value


def _fact_state(row):
    def dt(value):
        return datetime.fromisoformat(value) if isinstance(value, str) else value
    return sla_summary(SimpleNamespace(
        priority=row["priority"], status=row["status"], created_at=dt(row["created_at"]),
        first_response_at=dt(row["first_response_at"]), resolved_at=dt(row["resolved_at"]),
    ))


def build_report(db, *, period="this_week", start_date=None, end_date=None, filters=None):
    start, end, start_utc, end_utc = period_bounds(period, start_date, end_date)
    filters = filters or {}
    clauses = []
    params = {"start_utc": start_utc, "end_utc": end_utc}
    for key, column in (("department_id", "department_id"), ("assigned_manager_id", "assigned_manager_id")):
        if filters.get(key):
            clauses.append(f"{column} = :{key}")
            params[key] = int(filters[key])
    for key, column in (("category", "category"), ("priority", "priority"), ("status", "status")):
        if filters.get(key) and filters[key] not in {"all", "open"}:
            clauses.append(f"{column} = :{key}")
            params[key] = filters[key]
    if filters.get("status") == "open":
        clauses.append("status NOT IN ('resolved', 'closed')")
    if filters.get("status") == "unassigned":
        clauses.append("assigned_manager_id IS NULL AND status NOT IN ('resolved', 'closed')")
    elif filters.get("owner_state") == "unassigned":
        clauses.append("assigned_manager_id IS NULL")
    if filters.get("owner_state") == "unavailable":
        clauses.append("assigned_manager_id IS NOT NULL AND (owner_active IS FALSE OR owner_available IS FALSE)")
    if filters.get("q"):
        clauses.append("(lower(title) LIKE :search OR lower(requester_name) LIKE :search OR lower(requester_email) LIKE :search OR lower(requester_employee_id) LIKE :search)")
        params["search"] = "%" + str(filters["q"]).strip().lower() + "%"
    where = " AND ".join(clauses) if clauses else "1=1"
    raised_query = text("SELECT * FROM report_ticket_facts WHERE created_at >= :start_utc AND created_at < :end_utc AND " + where + " ORDER BY created_at, id")
    resolved_query = text("SELECT * FROM report_ticket_facts WHERE COALESCE(resolved_at, closed_at) >= :start_utc AND COALESCE(resolved_at, closed_at) < :end_utc AND " + where + " ORDER BY COALESCE(resolved_at, closed_at), id")
    rows = [dict(row._mapping) for row in db.execute(raised_query, params)]
    resolved_activity = [dict(row._mapping) for row in db.execute(resolved_query, params)]
    states = {row["id"]: _fact_state(row) for row in rows + resolved_activity}
    if filters.get("sla_state"):
        expected = {"on_track": "Within SLA", "at_risk": "At Risk", "missed": "Breached"}.get(filters["sla_state"])
        rows = [row for row in rows if states[row["id"]]["sla_status"] == expected]
        resolved_activity = [row for row in resolved_activity if states[row["id"]]["sla_status"] == expected]

    raised_department = Counter(row["department"] for row in rows)
    raised_category = Counter(row["category"] for row in rows)
    raised_priority = Counter(row["priority"] for row in rows)
    raised_type = Counter(row["ticket_type"] for row in rows)
    raised_series = Counter()
    resolved_series = Counter()
    resolved_by_admin = defaultdict(list)
    deadline_counts = Counter()
    for row in rows:
        created_at = datetime.fromisoformat(row["created_at"]) if isinstance(row["created_at"], str) else row["created_at"]
        created_local = created_at.replace(tzinfo=UTC).astimezone(REPORT_TZ)
        bucket = created_local.date().isoformat()
        raised_series[bucket] += 1
        state = states[row["id"]]
        deadline_counts[state["sla_status"]] += 1
    owners = list(db.scalars(select(User).where(User.role.in_(("manager", "admin")))))
    owner_by_id = {
        user.id: f"{user.name} ({ROLE_LABELS[user.role]})" if user.role == "admin" else user.name
        for user in owners
    }

    def owner_label(row):
        return owner_by_id.get(row["assigned_manager_id"], row["owner_name"] or "Unassigned")

    for row in resolved_activity:
        resolved_at = row["resolved_at"] or row["closed_at"]
        if isinstance(resolved_at, str):
            resolved_at = datetime.fromisoformat(resolved_at)
        resolved_local = resolved_at.replace(tzinfo=UTC).astimezone(REPORT_TZ)
        resolved_series[resolved_local.date().isoformat()] += 1
        state = states[row["id"]]
        name = owner_label(row)
        resolved_by_admin[name].append((state["resolution_time_hours"], state["sla_compliant"]))

    open_by_admin = Counter(owner_label(row) for row in rows if row["status"] not in {"resolved", "closed"})
    by_name = {
        owner_by_id[owner.id]: owner
        for owner in owners
    }
    for name in by_name:
        open_by_admin.setdefault(name, 0)
        resolved_by_admin.setdefault(name, [])
    workload = [{"ticket_admin": name, "open": count, "capacity": by_name[name].manager_capacity if name in by_name else None,
                 "category_skills": [skill.strip() for skill in (by_name[name].manager_skills or "").split(",") if skill.strip()] if name in by_name else []}
                for name, count in sorted(open_by_admin.items(), key=lambda item: item[0].casefold())]
    unassigned = sum(row["assigned_manager_id"] is None and row["status"] not in {"resolved", "closed"} for row in rows)
    resolved_rows = []
    for name, values in sorted(resolved_by_admin.items(), key=lambda item: item[0].casefold()):
        hours = [hours for hours, _ in values if hours is not None]
        resolved_rows.append({
            "ticket_admin": name,
            "resolved": len(values),
            "currently_open": open_by_admin.get(name, 0),
            "average_resolution_hours": round(sum(hours) / len(hours), 2) if hours else None,
            "on_time": sum(bool(on_time) for _, on_time in values),
            "missed": sum(not bool(on_time) for _, on_time in values),
        })
    raised_series_rows = [{"date": key, "count": raised_series[key]} for key in sorted(raised_series)]
    resolved_series_rows = [{"date": key, "count": resolved_series[key]} for key in sorted(resolved_series)]
    reassigned = []
    if rows:
        issue_ids = [row["id"] for row in rows]
        events = db.scalars(select(AuditEvent).where(
            AuditEvent.action == "ticket.reassigned", AuditEvent.object_type == "issue",
            AuditEvent.object_id.in_([str(issue_id) for issue_id in issue_ids]),
        ).order_by(AuditEvent.created_at.desc()).limit(1000))
        for event in events:
            details = json.loads(event.details or "{}")
            reassigned.append({
                "ticket_code": details.get("ticket_code", ""), "actor": event.actor_email,
                "from": details.get("previous_owner", "Unassigned"), "to": details.get("new_owner", ""),
                "reason": details.get("reason", ""), "at": event.created_at.isoformat() + "Z",
            })
    report = {
        "period": period, "start_date": start.isoformat(), "end_date": end.isoformat(),
        "timezone": "Asia/Calcutta", "week_definition": "Monday to Sunday",
        "generated_at": datetime.now(UTC).isoformat(), "total_raised": len(rows),
        "total_resolved": len(resolved_activity),
        "raised_by_day": raised_series_rows, "resolved_by_day": resolved_series_rows,
        "raised_by_department": [{"name": key, "count": value} for key, value in sorted(raised_department.items())],
        "raised_by_category": [{"name": key, "count": value} for key, value in sorted(raised_category.items())],
        "raised_by_priority": [{"name": key, "count": value} for key, value in sorted(raised_priority.items())],
        "raised_by_type": [{"name": key, "count": value} for key, value in sorted(raised_type.items())],
        "resolved_by_ticket_admin": resolved_rows,
        "workload_by_ticket_admin": workload, "unassigned_open": unassigned,
        "reassignments": reassigned,
        "deadline_performance": {"on_track": deadline_counts["Within SLA"], "at_risk": deadline_counts["At Risk"], "missed": deadline_counts["Breached"]},
    }
    return report


def report_tables(report):
    summary = [["Period", report["period"]], ["Selected dates", f"{report['start_date']} to {report['end_date']}"],
               ["Timezone", report["timezone"]], ["Week definition", report["week_definition"]],
               ["Generated at", report["generated_at"]], ["Tickets raised", report["total_raised"]],
               ["Tickets resolved", report["total_resolved"]]]
    tables = {
        "Raised": [["Date", "Tickets raised", "Tickets resolved"]] + [
            [day, next((x["count"] for x in report["raised_by_day"] if x["date"] == day), 0),
             next((x["count"] for x in report["resolved_by_day"] if x["date"] == day), 0)]
            for day in sorted({x["date"] for x in report["raised_by_day"] + report["resolved_by_day"]})],
        "Departments": [["Department", "Count"]] + [[x["name"], x["count"]] for x in report["raised_by_department"]],
        "Categories": [["Problem category", "Count"]] + [[x["name"], x["count"]] for x in report["raised_by_category"]],
        "Priorities": [["Priority", "Count"]] + [[x["name"], x["count"]] for x in report["raised_by_priority"]],
        "Types": [["Ticket type", "Count"]] + [[x["name"], x["count"]] for x in report["raised_by_type"]],
        "Resolved": [["Ticket Admin", "Resolved", "Currently open", "Average resolution hours", "On time", "Missed"]] + [
            [x["ticket_admin"], x["resolved"], x["currently_open"], x["average_resolution_hours"], x["on_time"], x["missed"]]
            for x in report["resolved_by_ticket_admin"]],
        "Workload": [["Ticket Admin", "Open tickets", "Capacity", "Category skills"]] + [
            [x["ticket_admin"], x["open"], x["capacity"], ", ".join(x["category_skills"])] for x in report["workload_by_ticket_admin"]],
        "Reassignments": [["Ticket", "Actor", "From", "To", "Reason", "Time"]] + [
            [x["ticket_code"], x["actor"], x["from"], x["to"], x["reason"], x["at"]] for x in report["reassignments"]],
        "Deadlines": [["State", "Count"], ["On track", report["deadline_performance"]["on_track"]],
                      ["At risk", report["deadline_performance"]["at_risk"]], ["Missed", report["deadline_performance"]["missed"]]],
    }
    return summary, tables


def csv_bytes(report, report_name):
    if report_name not in REPORTS:
        raise ValueError("Choose a valid report.")
    _, tables = report_tables(report)
    table_name = {"raised": "Raised", "resolved": "Resolved", "workload": "Workload", "deadlines": "Deadlines"}[report_name]
    rows = tables.get(table_name, [])
    output = io.StringIO(newline="")
    writer = csv.writer(output)
    for row in rows:
        writer.writerow([_safe(value) for value in row])
    return output.getvalue().encode("utf-8-sig")


def pdf_bytes(report):
    """Render a self-contained, paginated operational report PDF."""
    from xml.sax.saxutils import escape

    from reportlab.lib import colors
    from reportlab.lib.enums import TA_CENTER
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.lib.units import mm
    from reportlab.platypus import (
        Paragraph,
        SimpleDocTemplate,
        Spacer,
        Table,
        TableStyle,
    )

    output = io.BytesIO()
    document = SimpleDocTemplate(output, pagesize=landscape(A4), rightMargin=14 * mm,
                                 leftMargin=14 * mm, topMargin=14 * mm, bottomMargin=14 * mm,
                                 title="TNS Help Desk operational report", author="TNS Help Desk")
    styles = getSampleStyleSheet()
    styles.add(ParagraphStyle(name="ReportTitle", parent=styles["Title"], alignment=TA_CENTER,
                              textColor=colors.HexColor("#8B008B"), fontSize=18, leading=22))
    styles.add(ParagraphStyle(name="SmallCell", parent=styles["BodyText"], fontSize=8, leading=10))
    _, tables = report_tables(report)
    story = [Paragraph("TNS Help Desk · Operational report", styles["ReportTitle"]),
             Paragraph(f"{report['start_date']} to {report['end_date']} · {report['timezone']} · Week runs Monday to Sunday", styles["Normal"]),
             Spacer(1, 5 * mm),
             Paragraph(f"Tickets raised: <b>{report['total_raised']}</b> &nbsp;&nbsp; Tickets resolved: <b>{report['total_resolved']}</b> &nbsp;&nbsp; Unassigned open: <b>{report['unassigned_open']}</b>", styles["Heading3"]),
             Spacer(1, 3 * mm)]
    for title, rows in tables.items():
        if len(rows) <= 1:
            continue
        story.append(Paragraph(title, styles["Heading2"]))
        table_data = [[Paragraph(escape(unicodedata.normalize("NFKD", str(value)).encode("ascii", "replace").decode("ascii")), styles["SmallCell"]) for value in row] for row in rows]
        col_width = (landscape(A4)[0] - 28 * mm) / len(rows[0])
        table = Table(table_data, colWidths=[col_width] * len(rows[0]), repeatRows=1, hAlign="LEFT")
        table.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#8B008B")),
            ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
            ("GRID", (0, 0), (-1, -1), 0.35, colors.HexColor("#c9c2cd")),
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#f7f3f8")]),
            ("LEFTPADDING", (0, 0), (-1, -1), 5), ("RIGHTPADDING", (0, 0), (-1, -1), 5),
            ("TOPPADDING", (0, 0), (-1, -1), 4), ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
        ]))
        story.extend([table, Spacer(1, 3 * mm)])
    document.build(story)
    return output.getvalue()


def xlsx_bytes(report):
    summary, tables = report_tables(report)
    sheets = [("Summary", summary)] + list(tables.items())
    wb_ns = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
    rel_ns = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
    def worksheet(rows):
        root = Element(f"{{{wb_ns}}}worksheet")
        data = SubElement(root, f"{{{wb_ns}}}sheetData")
        for row_num, values in enumerate(rows, 1):
            row = SubElement(data, f"{{{wb_ns}}}row", {"r": str(row_num)})
            for col_num, value in enumerate(values, 1):
                letters = ""
                n = col_num
                while n:
                    n, rem = divmod(n - 1, 26)
                    letters = chr(65 + rem) + letters
                cell = SubElement(row, f"{{{wb_ns}}}c", {"r": f"{letters}{row_num}", "t": "inlineStr"})
                inline = SubElement(cell, f"{{{wb_ns}}}is")
                text_node = SubElement(inline, f"{{{wb_ns}}}t")
                text_node.text = _safe(value)
        return tostring(root, encoding="utf-8", xml_declaration=True)
    workbook = Element(f"{{{wb_ns}}}workbook")
    book_sheets = SubElement(workbook, f"{{{wb_ns}}}sheets")
    for idx, (name, _) in enumerate(sheets, 1):
        SubElement(book_sheets, f"{{{wb_ns}}}sheet", {"name": name[:31], "sheetId": str(idx), f"{{{rel_ns}}}id": f"rId{idx}"})
    root_rels = Element("Relationships", {"xmlns": "http://schemas.openxmlformats.org/package/2006/relationships"})
    SubElement(root_rels, "Relationship", {"Id": "rId1", "Type": "http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument", "Target": "xl/workbook.xml"})
    workbook_rels = Element("Relationships", {"xmlns": "http://schemas.openxmlformats.org/package/2006/relationships"})
    for idx in range(1, len(sheets) + 1):
        SubElement(workbook_rels, "Relationship", {"Id": f"rId{idx}", "Type": "http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet", "Target": f"worksheets/sheet{idx}.xml"})
    types = Element("Types", {"xmlns": "http://schemas.openxmlformats.org/package/2006/content-types"})
    SubElement(types, "Default", {"Extension": "rels", "ContentType": "application/vnd.openxmlformats-package.relationships+xml"})
    SubElement(types, "Default", {"Extension": "xml", "ContentType": "application/xml"})
    SubElement(types, "Override", {"PartName": "/xl/workbook.xml", "ContentType": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"})
    for idx in range(1, len(sheets) + 1):
        SubElement(types, "Override", {"PartName": f"/xl/worksheets/sheet{idx}.xml", "ContentType": "application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"})
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("[Content_Types].xml", tostring(types, encoding="utf-8", xml_declaration=True))
        archive.writestr("_rels/.rels", tostring(root_rels, encoding="utf-8", xml_declaration=True))
        archive.writestr("xl/workbook.xml", tostring(workbook, encoding="utf-8", xml_declaration=True))
        archive.writestr("xl/_rels/workbook.xml.rels", tostring(workbook_rels, encoding="utf-8", xml_declaration=True))
        for idx, (_, rows) in enumerate(sheets, 1):
            archive.writestr(f"xl/worksheets/sheet{idx}.xml", worksheet(rows))
    return output.getvalue()
