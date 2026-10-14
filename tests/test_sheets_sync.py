import io
import json

import pytest

from app.sheets_sync import (
    MASTER_HEADERS,
    AppsScriptSheetsClient,
    GoogleSheetsClient,
    SheetsSyncError,
    _column_letter,
)
from app.config import settings


def bare_client():
    client = object.__new__(GoogleSheetsClient)
    client.spreadsheet_id = "test-spreadsheet"
    client.session = None
    client._structure_ready = False
    return client


def test_existing_ticket_row_is_updated_instead_of_appended(monkeypatch):
    client = bare_client()
    requests = []
    monkeypatch.setattr(client, "_get_values", lambda sheet, cell_range: [["ISD-ABC123"]])
    monkeypatch.setattr(
        client,
        "_request",
        lambda method, path, **kwargs: requests.append((method, path, kwargs)) or {},
    )

    result = client._upsert_row("Master Tickets", "ISD-ABC123", ["ISD-ABC123", "Updated"])

    assert result == "UPDATE"
    assert len(requests) == 1
    assert requests[0][0] == "PUT"
    assert "A2:B2" in requests[0][1]


def test_existing_unrecognized_headers_are_never_overwritten(monkeypatch):
    client = bare_client()
    requests = []
    monkeypatch.setattr(client, "_get_values", lambda sheet, cell_range: [["Custom", "Existing"]])
    monkeypatch.setattr(
        client,
        "_request",
        lambda *args, **kwargs: requests.append((args, kwargs)),
    )

    with pytest.raises(SheetsSyncError, match="left unchanged"):
        client._ensure_headers("Master Tickets", MASTER_HEADERS)

    assert requests == []


def test_legacy_application_headers_are_extended_without_replacing_existing_columns(monkeypatch):
    client = bare_client()
    requests = []
    old_headers = MASTER_HEADERS[:22]
    monkeypatch.setattr(client, "_get_values", lambda sheet, cell_range: [old_headers])
    monkeypatch.setattr(
        client,
        "_request",
        lambda method, path, **kwargs: requests.append((method, path, kwargs)) or {},
    )

    client._ensure_headers("Master Tickets", MASTER_HEADERS)

    assert len(requests) == 1
    assert requests[0][0] == "PUT"
    assert requests[0][2]["body"]["values"] == [MASTER_HEADERS]


def test_column_letters_support_rows_wider_than_z():
    assert [_column_letter(index) for index in (1, 26, 27, 52, 53)] == [
        "A", "Z", "AA", "AZ", "BA",
    ]


def test_dashboard_with_existing_content_is_not_replaced(monkeypatch):
    client = bare_client()
    requests = []
    monkeypatch.setattr(client, "_get_values", lambda sheet, cell_range: [["User dashboard", "Existing report"]])
    monkeypatch.setattr(
        client,
        "_request",
        lambda *args, **kwargs: requests.append((args, kwargs)),
    )

    with pytest.raises(SheetsSyncError, match="was not overwritten"):
        client._ensure_dashboard()

    assert requests == []


def test_apps_script_client_sends_token_and_upserts(monkeypatch):
    monkeypatch.setattr(settings, "google_sheets_spreadsheet_id", "spreadsheet-id")
    monkeypatch.setattr(settings, "google_sheets_apps_script_url", "https://script.example/exec")
    monkeypatch.setattr(settings, "google_sheets_apps_script_token", "private-token")
    requests = []

    def fake_urlopen(request, timeout):
        requests.append((request, timeout))
        return io.BytesIO(b'{"ok":true,"operation":"INSERT"}')

    monkeypatch.setattr("app.sheets_sync.urlopen", fake_urlopen)
    client = AppsScriptSheetsClient()

    assert client._upsert("C2TC", "ISD-123", ["ISD-123", "Ticket"]) == "INSERT"
    request, timeout = requests[0]
    payload = json.loads(request.data.decode("utf-8"))
    assert request.full_url == "https://script.example/exec"
    assert timeout == 30
    assert payload == {
        "token": "private-token",
        "spreadsheetId": "spreadsheet-id",
        "action": "upsert",
        "sheet": "C2TC",
        "key": "ISD-123",
        "values": ["ISD-123", "Ticket"],
    }


def test_apps_script_client_reports_rejected_requests(monkeypatch):
    monkeypatch.setattr(settings, "google_sheets_spreadsheet_id", "spreadsheet-id")
    monkeypatch.setattr(settings, "google_sheets_apps_script_url", "https://script.example/exec")
    monkeypatch.setattr(settings, "google_sheets_apps_script_token", "private-token")
    monkeypatch.setattr(
        "app.sheets_sync.urlopen",
        lambda request, timeout: io.BytesIO(b'{"ok":false,"error":"Invalid integration token."}'),
    )
    client = AppsScriptSheetsClient()

    with pytest.raises(SheetsSyncError, match="Invalid integration token"):
        client._call("setup")


def test_apps_script_configuration_requires_url_and_token(monkeypatch):
    monkeypatch.setattr(settings, "google_sheets_spreadsheet_id", "spreadsheet-id")
    monkeypatch.setattr(settings, "google_sheets_apps_script_url", "https://script.example/exec")
    monkeypatch.setattr(settings, "google_sheets_apps_script_token", "")
    monkeypatch.setattr(settings, "google_sheets_service_account_file", "")
    monkeypatch.setattr(settings, "google_sheets_service_account_json", "")

    from app.sheets_sync import sheets_configured

    assert sheets_configured() is False
