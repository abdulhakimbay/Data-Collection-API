"""Google Sheets helpers for storing and updating tracking rows."""

from __future__ import annotations

import logging
import os
from dataclasses import dataclass
from typing import Any

from google.oauth2 import service_account
from googleapiclient.discovery import build

logger = logging.getLogger(__name__)

SCOPES = ["https://www.googleapis.com/auth/spreadsheets"]
PAGE_CITY_COLUMN_INDEX = 4
MESSENGER_COLUMN_INDEX = 15


@dataclass(frozen=True)
class SheetsSettings:
    """Purpose: Keep the Google Sheets runtime settings in one typed object."""

    sheets_id: str
    sheet_name: str
    service_account_file: str
    total_columns: int
    sheet_gid: int


_settings_cache: SheetsSettings | None = None
_settings_loaded = False
_spreadsheets_resource: Any | None = None
_client_initialized = False
_client_error: str | None = None


def _get_settings() -> SheetsSettings | None:
    """Purpose: Read and cache the Google Sheets settings from environment variables."""

    global _settings_cache, _settings_loaded

    if _settings_loaded:
        return _settings_cache

    _settings_loaded = True

    sheets_id = os.getenv("SHEETS_ID", "").strip()
    sheet_name = os.getenv("SHEET_NAME", "").strip()
    service_account_file = os.getenv("GOOGLE_SERVICE_ACCOUNT_FILE", "").strip()
    total_columns = int(os.getenv("SHEETS_TOTAL_COLUMNS", "15"))
    sheet_gid = int(os.getenv("SHEET_GID", "0"))

    missing_fields = [
        field_name
        for field_name, value in (
            ("SHEETS_ID", sheets_id),
            ("SHEET_NAME", sheet_name),
            ("GOOGLE_SERVICE_ACCOUNT_FILE", service_account_file),
        )
        if not value
    ]
    if missing_fields:
        logger.warning("google_sheets_not_configured", extra={"missing_fields": missing_fields})
        _settings_cache = None
        return None

    _settings_cache = SheetsSettings(
        sheets_id=sheets_id,
        sheet_name=sheet_name,
        service_account_file=service_account_file,
        total_columns=total_columns,
        sheet_gid=sheet_gid,
    )
    return _settings_cache


def _get_spreadsheets_resource() -> tuple[bool, Any]:
    """Purpose: Lazily create the Google Sheets client so placeholder secrets do not break startup."""

    global _spreadsheets_resource, _client_initialized, _client_error

    if _spreadsheets_resource is not None:
        return True, _spreadsheets_resource

    if _client_initialized:
        return False, _client_error or "Google Sheets client is not available"

    _client_initialized = True
    settings = _get_settings()
    if settings is None:
        _client_error = "Google Sheets is not configured"
        return False, _client_error

    try:
        credentials = service_account.Credentials.from_service_account_file(
            settings.service_account_file,
            scopes=SCOPES,
        )
        service = build("sheets", "v4", credentials=credentials)
        _spreadsheets_resource = service.spreadsheets()
        _client_error = None
        return True, _spreadsheets_resource
    except Exception as error:
        _client_error = str(error)
        logger.exception("google_sheets_client_init_failed")
        return False, _client_error


def _pad_row(values: list[object], total: int) -> list[object]:
    """Purpose: Return a row with a fixed column count by trimming or padding empty cells."""

    row = list(values)[:total]
    if len(row) < total:
        row.extend([""] * (total - len(row)))
    return row


def _col_letter(index_1_based: int) -> str:
    """Purpose: Convert a 1-based column index into its spreadsheet letter representation."""

    result = ""
    current = index_1_based
    while current:
        current, remainder = divmod(current - 1, 26)
        result = chr(65 + remainder) + result
    return result


def _build_cell_range(settings: SheetsSettings, row_index: int, column_index: int) -> str:
    """Purpose: Build an A1-style range for a single cell."""

    return f"{settings.sheet_name}!{_col_letter(column_index)}{row_index}"


def append_row_to_sheets(values: list[object]) -> tuple[bool, object]:
    """Purpose: Insert a new row below the header and write the event values into that row."""

    settings = _get_settings()
    resource_ok, resource = _get_spreadsheets_resource()
    if not settings or not resource_ok:
        return False, resource

    try:
        resource.batchUpdate(
            spreadsheetId=settings.sheets_id,
            body={
                "requests": [
                    {
                        "insertDimension": {
                            "range": {
                                "sheetId": settings.sheet_gid,
                                "dimension": "ROWS",
                                "startIndex": 1,
                                "endIndex": 2,
                            },
                            "inheritFromBefore": False,
                        }
                    }
                ]
            },
        ).execute()

        row = _pad_row(values, settings.total_columns)
        result = resource.values().update(
            spreadsheetId=settings.sheets_id,
            range=f"{settings.sheet_name}!A2",
            valueInputOption="RAW",
            body={"values": [row]},
        ).execute()
        logger.debug("google_sheets_row_appended")
        return True, result
    except Exception as error:
        logger.exception("google_sheets_append_failed")
        return False, str(error)


def find_row_by_id(record_id: str) -> int | None:
    """Purpose: Return the 1-based spreadsheet row index for the given record ID."""

    settings = _get_settings()
    resource_ok, resource = _get_spreadsheets_resource()
    if not settings or not resource_ok:
        return None

    try:
        result = resource.values().get(
            spreadsheetId=settings.sheets_id,
            range=f"{settings.sheet_name}!A:A",
        ).execute()
        values = result.get("values", [])
        for row_index, row in enumerate(values, start=1):
            if row and row[0] == record_id:
                return row_index
        return None
    except Exception:
        logger.exception("google_sheets_find_row_failed")
        return None


def update_cell(row_index: int, column_index: int, value: str) -> tuple[bool, object]:
    """Purpose: Update a single spreadsheet cell."""

    settings = _get_settings()
    resource_ok, resource = _get_spreadsheets_resource()
    if not settings or not resource_ok:
        return False, resource

    try:
        result = resource.values().update(
            spreadsheetId=settings.sheets_id,
            range=_build_cell_range(settings, row_index, column_index),
            valueInputOption="RAW",
            body={"values": [[value]]},
        ).execute()
        return True, result
    except Exception as error:
        logger.exception("google_sheets_update_cell_failed")
        return False, str(error)


def get_cell_value(row_index: int, column_index: int) -> tuple[bool, object]:
    """Purpose: Read a single spreadsheet cell value."""

    settings = _get_settings()
    resource_ok, resource = _get_spreadsheets_resource()
    if not settings or not resource_ok:
        return False, resource

    try:
        result = resource.values().get(
            spreadsheetId=settings.sheets_id,
            range=_build_cell_range(settings, row_index, column_index),
        ).execute()
        values = result.get("values", [])
        value = values[0][0] if values and values[0] else ""
        return True, value
    except Exception as error:
        logger.exception("google_sheets_get_cell_failed")
        return False, str(error)


def get_page_city_by_id(record_id: str) -> tuple[bool, object]:
    """Purpose: Read the stored `page_city` value for a previously saved click record."""

    row_index = find_row_by_id(record_id)
    if row_index is None:
        logger.warning("google_sheets_id_not_found", extra={"record_id": record_id})
        return False, "ID not found"

    return get_cell_value(row_index, PAGE_CITY_COLUMN_INDEX)


def update_messenger_by_id(record_id: str, messenger: str) -> tuple[bool, object]:
    """Purpose: Store the resolved messenger name for a previously saved click record."""

    row_index = find_row_by_id(record_id)
    if row_index is None:
        logger.warning("google_sheets_id_not_found", extra={"record_id": record_id})
        return False, "ID not found"

    return update_cell(row_index, MESSENGER_COLUMN_INDEX, messenger)
