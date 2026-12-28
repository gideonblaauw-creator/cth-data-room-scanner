"""
scanner/drive_link.py
Validate Google Drive submission URLs — folders only, never treat file links as folders.
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING

from scanner.config import assert_not_becaps_folder

if TYPE_CHECKING:
    from scanner.drive_client import DriveClient

FOLDER_MIME = "application/vnd.google-apps.folder"

_FILE_URL_MARKERS = (
    "/file/d/",
    "/document/d/",
    "/spreadsheets/d/",
    "/presentation/d/",
)

_FOLDER_URL_RE = re.compile(r"/drive/folders/([a-zA-Z0-9_-]+)")
_OPEN_ID_RE = re.compile(r"[?&]id=([a-zA-Z0-9_-]+)")
_RAW_ID_RE = re.compile(r"^[a-zA-Z0-9_-]{10,}$")

_FILE_LINK_ERROR = (
    "Ese enlace es de un archivo, no de una carpeta. Comparte la carpeta del data room "
    "(https://drive.google.com/drive/folders/…). "
    "/ That link points to a file, not a folder. Share the data room folder link instead."
)

_AMBIGUOUS_LINK_ERROR = (
    "No podemos verificar ese enlace sin acceso a Drive. Usa un enlace de carpeta "
    "(https://drive.google.com/drive/folders/…). "
    "/ We could not verify that link. Use a Google Drive folder link "
    "(https://drive.google.com/drive/folders/…)."
)

_INVALID_LINK_ERROR = (
    "No reconocemos ese enlace. Usa un enlace tipo "
    "https://drive.google.com/drive/folders/… o el ID de la carpeta (mín. 10 caracteres). "
    "/ Unrecognized link. Use a folder URL like "
    "https://drive.google.com/drive/folders/… or a folder ID (10+ characters)."
)

_BECAPS_ERROR = (
    "Esa carpeta no se puede escanear desde este formulario. "
    "/ That folder cannot be scanned from this form."
)


def is_obvious_file_share_url(url: str) -> bool:
    lower = (url or "").strip().lower()
    return any(marker in lower for marker in _FILE_URL_MARKERS)


def _reject_if_not_folder(
    folder_id: str, drive: DriveClient | None
) -> tuple[str | None, str | None]:
    try:
        assert_not_becaps_folder(folder_id, "scan")
    except PermissionError:
        return None, _BECAPS_ERROR

    if drive is None:
        return folder_id, None

    try:
        meta = drive.get_file_metadata(folder_id)
    except Exception:
        return None, _AMBIGUOUS_LINK_ERROR

    mime = meta.get("mimeType", "")
    if mime != FOLDER_MIME:
        return None, _FILE_LINK_ERROR
    return folder_id, None


def resolve_submission_folder_url(
    url_or_id: str,
    *,
    drive: DriveClient | None = None,
    require_drive_proof: bool = False,
) -> tuple[str | None, str | None]:
    """
    Resolve a founder-submitted Drive URL to a folder ID.
    File links and non-folder IDs are rejected — never mapped to another folder.
    """
    text = (url_or_id or "").strip()
    if not text:
        return None, _INVALID_LINK_ERROR.replace("No reconocemos", "Introduce un enlace")

    if is_obvious_file_share_url(text):
        return None, _FILE_LINK_ERROR

    folder_match = _FOLDER_URL_RE.search(text)
    if folder_match:
        folder_id = folder_match.group(1)
        if require_drive_proof or drive is not None:
            return _reject_if_not_folder(folder_id, drive)
        return _reject_if_not_folder(folder_id, None)

    open_match = _OPEN_ID_RE.search(text)
    if open_match:
        if drive is None:
            return None, _AMBIGUOUS_LINK_ERROR
        return _reject_if_not_folder(open_match.group(1), drive)

    if _RAW_ID_RE.fullmatch(text):
        if drive is None:
            return None, _AMBIGUOUS_LINK_ERROR
        return _reject_if_not_folder(text, drive)

    return None, _INVALID_LINK_ERROR


def optional_drive_client() -> DriveClient | None:
    """Return a Drive client when credentials are configured, else None."""
    try:
        from scanner.drive_client import DriveClient

        return DriveClient()
    except Exception:
        return None