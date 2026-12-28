"""Tests for scanner/crawl.py"""

from unittest.mock import patch

import pytest

from scanner.config import BECAPS_CALIBRATION_FOLDER_ID
from scanner.drive_link import FOLDER_MIME
from scanner.crawl import (
    MAX_CONTENT_CHARS_PER_FILE,
    MAX_FILES_TO_READ_FULLY,
    PRIORITY_FILE_KEYWORDS,
    extract_folder_id,
    parse_drive_folder,
    _priority_score,
    _mime_to_type,
)


class TestExtractFolderId:
    def test_full_url(self):
        url = "https://drive.google.com/drive/folders/1abcXYZ_123"
        assert extract_folder_id(url) == "1abcXYZ_123"

    def test_raw_id(self):
        with patch("scanner.drive_link.optional_drive_client") as mock_client:
            drive = mock_client.return_value
            drive.get_file_metadata.return_value = {"mimeType": FOLDER_MIME}
            fid = "abcdefghijklmnop"
            assert extract_folder_id(fid) == fid

    def test_url_with_query(self):
        url = "https://drive.google.com/open?id=abc123def456"
        with patch("scanner.drive_link.optional_drive_client") as mock_client:
            drive = mock_client.return_value
            drive.get_file_metadata.return_value = {"mimeType": FOLDER_MIME}
            assert extract_folder_id(url) == "abc123def456"

    def test_invalid_raises(self):
        with pytest.raises(ValueError):
            extract_folder_id("too short")

    def test_parse_drive_folder_friendly_error(self):
        folder_id, err = parse_drive_folder("bad")
        assert folder_id is None
        assert err is not None
        assert "No reconocemos" in err


class TestPriorityScore:
    def test_pitch_deck_high_priority(self):
        assert _priority_score("Pitch Deck v3.pdf") > _priority_score("random.txt")

    def test_keyword_in_name(self):
        for kw in ["one-pager", "cap table", "financial"]:
            assert _priority_score(f"company_{kw}.pdf") > 0


class TestMimeToType:
    def test_folder(self):
        assert _mime_to_type("application/vnd.google-apps.folder", "x") == "folder"

    def test_pdf(self):
        assert _mime_to_type("application/pdf", "doc.pdf") == "pdf"


class TestConstants:
    def test_caps_match_schema(self):
        assert MAX_FILES_TO_READ_FULLY == 20
        assert MAX_CONTENT_CHARS_PER_FILE == 4000

    def test_becaps_is_calibration(self):
        assert BECAPS_CALIBRATION_FOLDER_ID.startswith("1sg4Tl")
