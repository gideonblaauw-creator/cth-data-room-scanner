"""CleantechHUB brand styles and status-page UX."""

from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest

from app.ui import FORM_HTML


@pytest.fixture
def app_under_dataroom(mock_redis_queue, monkeypatch, tmp_path):
    monkeypatch.setenv("APPLICATION_ROOT", "/dataroom")
    monkeypatch.setenv("REDIS_URL", "redis://localhost:6379/0")
    import scanner.config as cfg

    sa = tmp_path / "sa.json"
    sa.write_text("{}", encoding="utf-8")
    monkeypatch.setattr(cfg, "APPLICATION_ROOT", "/dataroom")
    monkeypatch.setattr(cfg, "GOOGLE_APPLICATION_CREDENTIALS", str(sa))
    monkeypatch.setattr(cfg, "ANTHROPIC_API_KEY", "test-key")
    monkeypatch.setattr(cfg, "DATAROOM_AI_MODE", "inprocess")

    from app.main import create_app

    return create_app()


@pytest.fixture
def mock_redis_queue():
    with patch("app.main.Redis") as redis_cls, patch("app.main.Queue") as queue_cls:
        conn = MagicMock()
        conn.ping.return_value = True
        redis_cls.from_url.return_value = conn
        queue_cls.return_value = MagicMock()
        yield conn, queue_cls.return_value


def test_form_html_uses_cth_palette():
    assert "#0C498A" in FORM_HTML
    assert "#B2EEFA" in FORM_HTML
    assert "Open Sans" in FORM_HTML
    assert "CleantechHUB · Data Room Scanner" in FORM_HTML
    assert "Inspira. Actúa. Transforma." in FORM_HTML
    assert "cth-logo-white.png" in FORM_HTML
    assert "hero-colombia.webp" in FORM_HTML
    assert "full_name" in FORM_HTML
    assert "#991B1B" not in FORM_HTML
    assert "#2D6A4F" not in FORM_HTML


def test_index_has_branded_header(app_under_dataroom):
    res = app_under_dataroom.test_client().get("/dataroom/")
    assert res.status_code == 200
    assert "site-header" in res.text
    assert "btn-primary" in res.text
    assert 'class="lang-toggle"' in res.text
    assert "/static/cth-logo-white.png" in res.text


def test_ui_lang_cookie_and_header_toggle(app_under_dataroom):
    client = app_under_dataroom.test_client()
    res = client.get("/dataroom/?ui_lang=en")
    assert res.status_code == 200
    assert "Due diligence report" in res.text
    assert 'lang_href_en' not in res.text  # template renders URLs, not var names
    assert "ui_lang=en" in res.text or 'ui_lang=en' in res.text
    cookies = res.headers.getlist("Set-Cookie")
    assert any("cth_ui_lang=en" in c for c in cookies)

    res2 = client.get("/dataroom/")
    assert "Due diligence report" in res2.text


def test_validation_preserves_lang_selection(app_under_dataroom):
    client = app_under_dataroom.test_client()
    res = client.post(
        "/dataroom/scan",
        data={
            "drive_url": "",
            "company_name": "",
            "full_name": "",
            "email": "",
            "phone": "",
            "lang": "en",
            "ui_lang": "en",
        },
    )
    assert res.status_code == 200
    assert 'name="ui_lang" value="en"' in res.text
    assert '<option value="en" selected>' in res.text


def test_unknown_job_returns_404(app_under_dataroom):
    with patch("app.main.Job") as job_cls:
        job_cls.fetch.side_effect = RuntimeError("missing")
        res = app_under_dataroom.test_client().get("/dataroom/status/missing-id")
    assert res.status_code == 404


def _status_job_mock():
    from app.agent import AGENT_STATE_COMPLETED, META_AGENT_RESULT, META_AGENT_STATE

    job = MagicMock()
    job.is_finished = False
    job.is_failed = False
    job.result = None
    job.exc_info = None
    job.get_status.return_value = "started"
    job.meta = {
        META_AGENT_STATE: AGENT_STATE_COMPLETED,
        "report_url": "https://docs.google.com/document/d/abc/edit",
        META_AGENT_RESULT: {
            "company_name": "Co",
            "overall_score": 3.5,
            "recommendation": "go",
        },
        "submission": {
            "full_name": "Test Founder",
            "email": "founder@test.co",
            "phone": "+57 300 000 0000",
            "source_mode": "drive",
        },
    }
    job.refresh = MagicMock()
    return job


def test_status_page_es_has_no_english_labels(app_under_dataroom):
    with patch("app.main.Job") as job_cls, patch("app.main.sweep_agent_timeouts"), patch(
        "app.main.apply_agent_timeout_for_job"
    ):
        job_cls.fetch.return_value = _status_job_mock()
        res = app_under_dataroom.test_client().get("/dataroom/status/job-1?ui_lang=es")

    assert res.status_code == 200
    text = res.text
    for forbidden in (
        "Company:",
        "Contact:",
        "Score:",
        "Email:",
        "Phone:",
        "Source:",
        "Scan status",
        "Open your report",
        "Job ID:",
    ):
        assert forbidden not in text
    assert "Inspira. Actúa. Transforma." in text
    assert "Empresa:" in text


def test_status_page_en_has_no_spanish_labels_except_tagline(app_under_dataroom):
    with patch("app.main.Job") as job_cls, patch("app.main.sweep_agent_timeouts"), patch(
        "app.main.apply_agent_timeout_for_job"
    ):
        job_cls.fetch.return_value = _status_job_mock()
        res = app_under_dataroom.test_client().get("/dataroom/status/job-1?ui_lang=en")

    assert res.status_code == 200
    text = res.text
    for forbidden in (
        "Empresa:",
        "Contacto:",
        "Puntuación:",
        "Correo:",
        "Teléfono:",
        "Origen:",
        "Estado del escaneo",
        "Abrir informe",
        "ID del trabajo",
    ):
        assert forbidden not in text
    assert "Inspira. Actúa. Transforma." in text
    assert "Company:" in text


def test_index_email_placeholder_localized(app_under_dataroom):
    client = app_under_dataroom.test_client()
    es = client.get("/dataroom/?ui_lang=es")
    en = client.get("/dataroom/?ui_lang=en")
    assert "fundador@empresa.com" in es.text
    assert "founder@company.com" in en.text
    assert "fundador@empresa.com" not in en.text


def test_status_page_hides_scan_form_when_job_present(app_under_dataroom):
    with patch("app.main.Job") as job_cls, patch("app.main.sweep_agent_timeouts"), patch(
        "app.main.apply_agent_timeout_for_job"
    ):
        job_cls.fetch.return_value = _status_job_mock()
        res = app_under_dataroom.test_client().get("/dataroom/status/job-1")

    assert res.status_code == 200
    assert 'name="drive_url"' not in res.text
    assert "btn-primary" in res.text
    assert "Abrir informe" in res.text