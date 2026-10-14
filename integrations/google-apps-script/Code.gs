const ALLOWED_SHEETS = new Set([
  "Master Tickets",
  "C2TC",
  "C2FC",
  "C2C",
  "C2IC",
  "Dashboard Reports",
  "Sync Log",
  "Ticket Comments",
  "Ticket History",
]);

function doPost(event) {
  let payload;
  try {
    payload = JSON.parse(event.postData.contents);
  } catch (error) {
    return jsonResponse({ ok: false, error: "Request body must be valid JSON." });
  }

  const properties = PropertiesService.getScriptProperties();
  const expectedToken = properties.getProperty("TNS_SYNC_TOKEN");
  const expectedSpreadsheetId = properties.getProperty("SPREADSHEET_ID");
  if (!expectedToken || payload.token !== expectedToken) {
    return jsonResponse({ ok: false, error: "Invalid integration token." });
  }
  if (!expectedSpreadsheetId || payload.spreadsheetId !== expectedSpreadsheetId) {
    return jsonResponse({ ok: false, error: "Spreadsheet ID does not match script configuration." });
  }

  const lock = LockService.getScriptLock();
  if (!lock.tryLock(20000)) {
    return jsonResponse({ ok: false, error: "Another spreadsheet operation is in progress." });
  }
  try {
    const spreadsheet = SpreadsheetApp.openById(expectedSpreadsheetId);
    if (payload.action === "setup") {
      setupSheets(spreadsheet, payload);
      return jsonResponse({ ok: true });
    }
    if (payload.action === "upsert") {
      const operation = upsertRow(spreadsheet, payload);
      return jsonResponse({ ok: true, operation: operation });
    }
    return jsonResponse({ ok: false, error: "Unsupported action." });
  } catch (error) {
    return jsonResponse({ ok: false, error: String(error.message || error) });
  } finally {
    lock.releaseLock();
  }
}

function authorizeSpreadsheetAccess() {
  const spreadsheetId = PropertiesService.getScriptProperties().getProperty("SPREADSHEET_ID");
  if (!spreadsheetId) throw new Error("Set the SPREADSHEET_ID script property first.");
  SpreadsheetApp.openById(spreadsheetId).getSheets();
}

function setupSheets(spreadsheet, payload) {
  if (!Array.isArray(payload.sheets) || !Array.isArray(payload.dashboardRows)) {
    throw new Error("The setup request is missing worksheet definitions.");
  }
  payload.sheets.forEach(function (definition) {
    if (!ALLOWED_SHEETS.has(definition.title) || !Array.isArray(definition.headers)) {
      throw new Error("Invalid worksheet definition.");
    }
    ensureHeaders(spreadsheet, definition.title, definition.headers);
  });
  const dashboard = spreadsheet.getSheetByName("Dashboard Reports") ||
    spreadsheet.insertSheet("Dashboard Reports");
  ensureDashboard(dashboard, payload.dashboardRows);
}

function ensureHeaders(spreadsheet, title, headers) {
  let sheet = spreadsheet.getSheetByName(title);
  if (!sheet) sheet = spreadsheet.insertSheet(title);
  const lastColumn = Math.max(sheet.getLastColumn(), headers.length);
  const current = sheet.getRange(1, 1, 1, lastColumn).getValues()[0];
  const hasHeaders = current.some(function (value) { return value !== ""; });
  if (!hasHeaders) {
    sheet.getRange(1, 1, 1, headers.length).setValues([headers]);
    sheet.setFrozenRows(1);
    return;
  }
  const normalized = current.slice();
  while (normalized.length && normalized[normalized.length - 1] === "") normalized.pop();
  if (JSON.stringify(normalized) !== JSON.stringify(headers)) {
    if (headers.slice(0, normalized.length).every(function (header, index) {
      return normalized[index] === header;
    })) {
      sheet.getRange(1, 1, 1, headers.length).setValues([headers]);
      sheet.setFrozenRows(1);
      return;
    }
    throw new Error("Worksheet '" + title + "' has different headers; its existing content was left unchanged.");
  }
}

function ensureDashboard(sheet, rows) {
  const lastRow = sheet.getLastRow();
  const hasContent = lastRow > 0 &&
    sheet.getRange(1, 1, lastRow, Math.max(1, sheet.getLastColumn()))
      .getValues()
      .some(function (row) { return row.some(function (value) { return value !== ""; }); });
  if (hasContent) {
    const marker = sheet.getRange("A1:B2").getValues();
    if (
      marker[0][0] === rows[0][0] &&
      marker[1][0] === "Total Tickets" &&
      String(marker[1][1]).startsWith("=")
    ) {
      writeDashboard(sheet, rows);
      return;
    }
    throw new Error("Dashboard Reports contains existing content; it was not overwritten.");
  }

  writeDashboard(sheet, rows);
}

function writeDashboard(sheet, rows) {
  const width = rows.reduce(function (max, row) { return Math.max(max, row.length); }, 0);
  const values = rows.map(function (row) {
    return Array.from({ length: width }, function (_, index) {
      const value = row[index] == null ? "" : row[index];
      return typeof value === "string" && value.startsWith("=") ? "" : value;
    });
  });
  sheet.getRange(1, 1, values.length, width).setValues(values);
  rows.forEach(function (row, rowIndex) {
    row.forEach(function (value, columnIndex) {
      if (typeof value === "string" && value.startsWith("=")) {
        sheet.getRange(rowIndex + 1, columnIndex + 1).setFormula(value);
      }
    });
  });
  sheet.setFrozenRows(1);
}

function upsertRow(spreadsheet, payload) {
  if (
    !ALLOWED_SHEETS.has(payload.sheet) ||
    payload.sheet === "Dashboard Reports" ||
    !Array.isArray(payload.values) ||
    !payload.key ||
    payload.values[0] !== payload.key
  ) {
    throw new Error("Invalid worksheet row request.");
  }
  const sheet = spreadsheet.getSheetByName(payload.sheet);
  if (!sheet) throw new Error("Worksheet '" + payload.sheet + "' has not been initialized.");

  const lastRow = Math.max(sheet.getLastRow(), 1);
  const matches = lastRow > 1
    ? sheet.getRange(2, 1, lastRow - 1, 1).createTextFinder(String(payload.key))
        .matchEntireCell(true).findNext()
    : null;
  const rowNumber = matches ? matches.getRow() : lastRow + 1;
  const values = payload.values.map(function (value) {
    if (typeof value === "string" && value.startsWith("=")) return "'" + value;
    return value;
  });
  sheet.getRange(rowNumber, 1, 1, values.length).setValues([values]);
  return matches ? "UPDATE" : "INSERT";
}

function jsonResponse(value) {
  return ContentService.createTextOutput(JSON.stringify(value))
    .setMimeType(ContentService.MimeType.JSON);
}
