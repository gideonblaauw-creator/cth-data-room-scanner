"""Drive folder URL validation — reject file links."""

from __future__ import annotations

from unittest.mock import MagicMock

import pytest

from scanner.drive_link import (
    FOLDER_MIME,
    is_obvious_file_share_url,
    resolve_submission_folder_url,
)


class TestObviousFileUrls:
    def test_detects_file_paths(self):
        assert is_obvious_file_share_url(
            "https://drive.google.com/file/d/abc123/view"
        )
        assert is_obvious_file_share_url(
            "https://docs.google.com/document/d/abc123/edit"
        )

    def test_folder_path_not_file(self):
        assert not is_obvious_file_share_url(
            "https://drive.google.com/drive/folders/abcdefghij"
        )


class TestResolveSubmissionFolder:
    def test_rejects_file_url_before_enqueue(self):
        folder_id, err = resolve_submission_folder_url(
            "https://drive.google.com/file/d/abc1234567/view"
        )
        assert folder_id is None
        assert err
        assert "archivo" in err or "file" in err.lower()

    def test_accepts_folder_url_without_drive_client(self):
        folder_id, err = resolve_submission_folder_url(
            "https://drive.google.com/drive/folders/abc1234567"
        )
        assert err is None
        assert folder_id == "abc1234567"

    def test_open_id_requires_drive_proof(self):
        folder_id, err = resolve_submission_folder_url(
            "https://drive.google.com/open?id=abc1234567"
        )
        assert folder_id is None
        assert err

    def test_open_id_rejects_non_folder(self):
        drive = MagicMock()
        drive.get_file_metadata.return_value = {
            "mimeType": "application/vnd.google-apps.document",
        }
        folder_id, err = resolve_submission_folder_url(
            "https://drive.google.com/open?id=abc1234567",
            drive=drive,
        )
        assert folder_id is None
        assert err
        drive.get_file_metadata.assert_called_once_with("abc1234567")

    def test_open_id_accepts_folder(self):
        drive = MagicMock()
        drive.get_file_metadata.return_value = {"mimeType": FOLDER_MIME}
        folder_id, err = resolve_submission_folder_url(
            "https://drive.google.com/open?id=folder1234567",
            drive=drive,
        )
        assert err is None
        assert folder_id == "folder1234567"