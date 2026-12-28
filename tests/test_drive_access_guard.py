"""Drive permission guard before crawl."""

from __future__ import annotations

from unittest.mock import MagicMock

import pytest

from scanner.drive_access_guard import (
    DriveAccessCheckError,
    assert_drive_not_publicly_shared,
    check_folder_tree_not_public,
    check_resource_permissions,
)


def test_blocks_anyone_permission():
    drive = MagicMock()
    drive.list_permissions.return_value = [
        {"type": "user", "emailAddress": "a@b.test", "role": "reader"},
        {"type": "anyone", "role": "reader"},
    ]
    err = check_resource_permissions(drive, "folder1", name="Deck")
    assert isinstance(err, DriveAccessCheckError)
    assert "pública" in err.message_es.lower() or "público" in err.message_es.lower()


def test_verify_failed_when_api_errors():
    drive = MagicMock()
    drive.list_permissions.side_effect = RuntimeError("api down")
    err = check_resource_permissions(drive, "folder1")
    assert isinstance(err, DriveAccessCheckError)
    assert "verificar" in err.message_es.lower()


def test_passes_when_only_named_users():
    drive = MagicMock()
    drive.list_permissions.return_value = [
        {"type": "user", "emailAddress": "sa@gserviceaccount.com", "role": "reader"},
    ]
    drive.list_children.return_value = []
    assert_drive_not_publicly_shared("folder-id", drive=drive)


def test_production_blocks_when_tree_exceeds_cap(monkeypatch):
    import scanner.config as cfg

    monkeypatch.setattr(cfg, "DATAROOM_ENV", "production")
    drive = MagicMock()
    drive.list_permissions.return_value = [
        {"type": "user", "emailAddress": "a@b.test", "role": "reader"},
    ]
    drive.list_children.return_value = [{"id": "child1", "name": "f", "mimeType": "text/plain"}]
    err = check_folder_tree_not_public("folder-id", drive=drive, max_items=1)
    assert isinstance(err, DriveAccessCheckError)
    assert "more than" in err.message_en.lower()


def test_production_requires_credentials(monkeypatch):
    import scanner.config as cfg

    monkeypatch.setattr(cfg, "DATAROOM_ENV", "production")
    with pytest.raises(DriveAccessCheckError):
        assert_drive_not_publicly_shared("folder-id", drive=None)