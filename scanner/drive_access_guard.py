"""
scanner/drive_access_guard.py
Reject Google Drive folders that are publicly or domain-wide shared before crawl.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any

from scanner.drive_client import DriveClient

logger = logging.getLogger(__name__)

# Cap tree walk for very large data rooms (permissions check only).
_MAX_ITEMS = 500

_RISKY_PERMISSION_TYPES = frozenset({"anyone", "domain"})


@dataclass(frozen=True)
class DriveAccessCheckError(Exception):
    """Drive folder cannot be scanned safely."""

    message_es: str
    message_en: str

    def bilingual_message(self) -> str:
        return f"{self.message_es} / {self.message_en}"


def _public_permission_error(name: str) -> DriveAccessCheckError:
    label = f" ({name})" if name else ""
    return DriveAccessCheckError(
        message_es=(
            "Este data room tiene acceso público o amplio en Google Drive"
            f"{label}. Restringe el acceso (solo personas invitadas) antes de enviar."
        ),
        message_en=(
            "This data room has public or wide Google Drive access"
            f"{label}. Restrict access (invited people only) before submitting."
        ),
    )


def _verify_failed_error() -> DriveAccessCheckError:
    return DriveAccessCheckError(
        message_es=(
            "No pudimos verificar los permisos de la carpeta de Google Drive. "
            "Asegúrate de que CTH tenga acceso como lector y que no sea pública; "
            "luego inténtalo de nuevo."
        ),
        message_en=(
            "We could not verify Google Drive folder permissions. "
            "Ensure CTH has viewer access and the folder is not public; then try again."
        ),
    )


def permission_is_public_or_domain_wide(perm: dict[str, Any]) -> bool:
    ptype = (perm.get("type") or "").strip().lower()
    if ptype in _RISKY_PERMISSION_TYPES:
        return True
    if ptype == "anyoneWithLink":
        return True
    return False


def check_resource_permissions(
    drive: DriveClient,
    file_id: str,
    *,
    name: str = "",
) -> DriveAccessCheckError | None:
    try:
        perms = drive.list_permissions(file_id)
    except Exception as exc:
        logger.warning(
            "drive_access_guard: could not list permissions file_id=%s: %s",
            file_id,
            exc,
        )
        return _verify_failed_error()
    for perm in perms:
        if permission_is_public_or_domain_wide(perm):
            return _public_permission_error(name)
    return None


def check_folder_tree_not_public(
    folder_id: str,
    *,
    drive: DriveClient | None = None,
    max_items: int = _MAX_ITEMS,
) -> DriveAccessCheckError | None:
    """
    Walk folder + descendants; return an error if any item has public/domain perms.
    """
    client = drive or DriveClient()
    checked = 0
    stack: list[tuple[str, str]] = [(folder_id, "")]

    while stack:
        fid, name = stack.pop()
        err = check_resource_permissions(client, fid, name=name)
        if err:
            return err
        checked += 1
        if checked > max_items:
            logger.warning(
                "drive_access_guard: stopped after %s items (folder %s)",
                max_items,
                folder_id,
            )
            break
        try:
            children = client.list_children(fid)
        except Exception as exc:
            logger.warning(
                "drive_access_guard: list_children failed folder=%s: %s", fid, exc
            )
            return _verify_failed_error()
        for child in children:
            cid = child.get("id")
            if not cid:
                continue
            mime = child.get("mimeType") or ""
            cname = str(child.get("name") or "")
            if mime == "application/vnd.google-apps.folder":
                stack.append((cid, cname))
            else:
                stack.append((cid, cname))
    return None


def assert_drive_not_publicly_shared(
    folder_id: str,
    *,
    drive: DriveClient | None = None,
) -> None:
    err = check_folder_tree_not_public(folder_id, drive=drive)
    if err:
        raise err