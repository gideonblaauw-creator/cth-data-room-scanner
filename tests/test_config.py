"""Tests for scanner/config.py and upload guards"""

import pytest

from scanner.config import (
    BECAPS_CALIBRATION_FOLDER_ID,
    DEFAULT_REPORTS_FOLDER_ID,
    UploadSigningNotConfiguredError,
    assert_not_becaps_folder,
    assert_upload_signing_ready,
    upload_signing_secret_bytes,
)


class TestBecapsGuard:
    def test_blocks_becaps_write(self):
        with pytest.raises(PermissionError, match="read-only"):
            assert_not_becaps_folder(BECAPS_CALIBRATION_FOLDER_ID, "upload")

    def test_allows_reports_folder(self):
        assert_not_becaps_folder(DEFAULT_REPORTS_FOLDER_ID, "upload")

    def test_allows_other_folders(self):
        assert_not_becaps_folder("some-other-folder-id", "upload")


class TestUploadSigning:
    def test_production_requires_secret(self, monkeypatch):
        import scanner.config as cfg

        monkeypatch.setattr(cfg, "DATAROOM_ENV", "production")
        monkeypatch.setattr(cfg, "UPLOAD_SIGNING_SECRET", "")
        monkeypatch.setattr(cfg, "DATAROOM_CALLBACK_TOKEN", "")
        with pytest.raises(UploadSigningNotConfiguredError):
            assert_upload_signing_ready()
        with pytest.raises(UploadSigningNotConfiguredError):
            upload_signing_secret_bytes()

    def test_dev_allows_fallback(self, monkeypatch):
        import scanner.config as cfg

        monkeypatch.setattr(cfg, "DATAROOM_ENV", "")
        monkeypatch.setattr(cfg, "UPLOAD_SIGNING_SECRET", "")
        monkeypatch.setattr(cfg, "DATAROOM_CALLBACK_TOKEN", "")
        secret = upload_signing_secret_bytes()
        assert secret


class TestApplicationRootEnv:
    def test_script_name_becomes_application_root(self, monkeypatch):
        monkeypatch.setenv("SCRIPT_NAME", "dataroom")
        monkeypatch.delenv("APPLICATION_ROOT", raising=False)
        import importlib

        import scanner.config as cfg

        importlib.reload(cfg)
        try:
            assert cfg.APPLICATION_ROOT == "/dataroom"
        finally:
            monkeypatch.delenv("SCRIPT_NAME", raising=False)
            importlib.reload(cfg)
