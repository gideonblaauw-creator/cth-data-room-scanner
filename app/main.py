"""
app/main.py
Thin HTTP form for submitting data-room scans.
Binds to 127.0.0.1 by default — Caddy terminates TLS at the edge.
"""

from __future__ import annotations

import logging
import uuid
from datetime import datetime, timezone
from pathlib import Path

from flask import Flask, make_response, redirect, render_template_string, request, send_file, url_for
from werkzeug.exceptions import RequestEntityTooLarge
from redis import Redis
from rq import Queue
from rq.job import Job
from werkzeug.middleware.proxy_fix import ProxyFix

from app.agent import (
    agent_error_message,
    agent_env_configured,
    apply_agent_timeout_for_job,
    is_agent_mode,
    process_agent_callback,
    sweep_agent_timeouts,
    verify_callback_auth,
)
from app.status_display import (
    agent_status_key,
    build_status_context,
)
from app.ui import FORM_HTML
from app.ui_lang import attach_ui_lang_cookie, lang_toggle_href, resolve_ui_lang
from app.wsgi import ScriptNameMiddleware
from scanner import config as scanner_config
from scanner.config import APP_HOST, APP_PORT, REDIS_URL, RQ_QUEUE_NAME
from app.submission_files import (
    resolve_stored_path,
    save_job_uploads,
    verify_signed_upload,
)
from app.submission_meta import build_submission_record, persist_submission_on_job
from app.validation import (
    legacy_contact_display,
    normalize_phone_e164,
    validate_email,
    validate_full_name,
    validate_phone,
)
from scanner.crawl import parse_drive_folder

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

def _job_status_label(status: object) -> str:
    """RQ 3 returns JobStatus enums — badge CSS needs plain 'failed' / 'finished'."""
    if hasattr(status, "value"):
        return str(status.value)
    text = str(status)
    if text.startswith("JobStatus."):
        return text.split(".", 1)[1].lower()
    return text


def _format_job_error(exc_info: str | None, meta: dict) -> str:
    """User-facing job failure text — no Python tracebacks in the browser."""
    if meta.get("error"):
        return str(meta["error"])
    if not exc_info:
        return "Unknown error"
    lines = [ln.strip() for ln in str(exc_info).strip().splitlines() if ln.strip()]
    for line in reversed(lines):
        if line.endswith(":"):
            continue
        if line.startswith("Traceback"):
            continue
        if line.startswith("File "):
            continue
        return line
    return lines[-1] if lines else "Scan failed"


def _drive_share_hint_html() -> str | None:
    if not is_agent_mode():
        return None
    share_email = scanner_config.DATAROOM_SHARE_WITH_EMAIL
    email_line_es = ""
    email_line_en = ""
    if share_email:
        email_line_es = (
            f"<p>Alternativamente, comparte la carpeta con "
            f"<strong>{share_email}</strong> (solo lectura).</p>"
        )
        email_line_en = (
            f"<p>Alternatively, share the folder with "
            f"<strong>{share_email}</strong> (view only).</p>"
        )
    return (
        "<h2>Acceso a Google Drive / Google Drive access</h2>"
        "<p><strong>ES:</strong> Comparte la carpeta del data room como "
        "&laquo;Cualquier persona con el enlace puede ver&raquo;.</p>"
        f"{email_line_es}"
        "<p><strong>EN:</strong> Share your data room folder as "
        "&laquo;Anyone with the link can view&raquo;.</p>"
        f"{email_line_en}"
    )


def _inprocess_ai_ready() -> bool:
    if not scanner_config.ANTHROPIC_API_KEY:
        return False
    creds = scanner_config.GOOGLE_APPLICATION_CREDENTIALS
    if not creds:
        return False
    return Path(creds).is_file()


def _agent_job_timeout_spec() -> str:
    """Worker only dispatches webhook — short RQ timeout is enough."""
    return "10m"


def _lang_toggle_urls(endpoint: str, **kwargs: str) -> dict[str, str]:
    return {
        "lang_href_es": lang_toggle_href(endpoint, "es", **kwargs),
        "lang_href_en": lang_toggle_href(endpoint, "en", **kwargs),
    }


def _render_form(**kwargs):
    ui_lang = kwargs.get("ui_lang") or resolve_ui_lang(request)
    if ui_lang not in ("es", "en"):
        ui_lang = "es"
    kwargs["ui_lang"] = ui_lang
    job_id = kwargs.get("job_id")
    if job_id:
        kwargs.update(_lang_toggle_urls("job_status", job_id=job_id))
    else:
        kwargs.update(_lang_toggle_urls("index"))
    resp = make_response(render_template_string(FORM_HTML, **kwargs))
    return attach_ui_lang_cookie(resp, ui_lang)


def _apply_proxy_and_prefix_middleware(app: Flask, application_root: str) -> None:
    """Trust X-Forwarded-* from Caddy; honor APPLICATION_ROOT / SCRIPT_NAME."""
    app.wsgi_app = ScriptNameMiddleware(app.wsgi_app, application_root)
    # When APPLICATION_ROOT is set, PATH_INFO is normalized in ScriptNameMiddleware;
    # avoid stacking X-Forwarded-Prefix onto SCRIPT_NAME.
    app.wsgi_app = ProxyFix(
        app.wsgi_app,
        x_for=1,
        x_proto=1,
        x_host=1,
        x_prefix=0 if application_root else 1,
    )


def create_app() -> Flask:
    scanner_config.assert_upload_signing_ready()
    application_root = scanner_config.APPLICATION_ROOT
    app = Flask(__name__, static_folder="static", static_url_path="/static")
    app.config["MAX_CONTENT_LENGTH"] = scanner_config.MAX_UPLOAD_BYTES
    if application_root:
        app.config["APPLICATION_ROOT"] = application_root

    redis_conn = Redis.from_url(REDIS_URL)
    queue = Queue(RQ_QUEUE_NAME, connection=redis_conn)
    app.extensions["redis"] = redis_conn
    app.extensions["queue"] = queue

    @app.errorhandler(RequestEntityTooLarge)
    def handle_request_too_large(_exc: RequestEntityTooLarge):
        ui_lang = resolve_ui_lang(request)
        return (
            _render_form(
                lang="es",
                ui_lang=ui_lang,
                drive_share_hint=_drive_share_hint_html(),
                form_error=(
                    "La solicitud es demasiado grande (máx. "
                    f"{scanner_config.MAX_UPLOAD_BYTES // (1024 * 1024)} MB). "
                    "/ Request too large."
                ),
            ),
            413,
        )

    @app.route("/", methods=["GET"])
    def index():
        ui_lang = resolve_ui_lang(request)
        return _render_form(
            lang="es",
            ui_lang=ui_lang,
            drive_share_hint=_drive_share_hint_html(),
        )

    @app.route("/scan", methods=["POST"])
    def submit_scan():
        drive_url = request.form.get("drive_url", "").strip()
        company_name = request.form.get("company_name", "").strip()
        legacy_contact = request.form.get("contact", "").strip()
        full_name = request.form.get("full_name", "").strip()
        email = request.form.get("email", "").strip()
        phone = request.form.get("phone", "").strip()
        lang = request.form.get("lang", "es")
        ui_lang = request.form.get("ui_lang", request.form.get("lang", "es"))
        if ui_lang not in ("es", "en"):
            ui_lang = "es"
        context_notes = request.form.get("context_notes", "").strip()
        source_mode = request.form.get("source_mode", "drive").strip() or "drive"

        if not full_name and not email and legacy_contact:
            if "@" in legacy_contact:
                email = legacy_contact
            else:
                full_name = legacy_contact

        form_ctx = {
            "drive_url": drive_url,
            "company_name": company_name,
            "full_name": full_name,
            "email": email,
            "phone": phone,
            "contact": legacy_contact,
            "lang": lang,
            "ui_lang": ui_lang,
            "context_notes": context_notes,
            "source_mode": source_mode,
            "drive_share_hint": _drive_share_hint_html(),
        }

        def render_error(message: str):
            return _render_form(form_error=message, **form_ctx)

        if not company_name:
            return render_error(
                "Indica el nombre de la empresa. / Enter the company name."
            )

        for err in (
            validate_full_name(full_name),
            validate_email(email),
            validate_phone(phone),
        ):
            if err:
                return render_error(err)
        phone = normalize_phone_e164(phone)

        uploads = request.files.getlist("dataroom_files")
        has_files = any(f and f.filename for f in uploads)
        has_drive = bool(drive_url)

        if has_drive and has_files:
            return render_error(
                "Elige solo Drive o solo archivos subidos, no ambos. "
                "/ Choose either Drive or file upload, not both."
            )
        if not has_drive and not has_files:
            return render_error(
                "Indica un enlace de Drive o sube archivos del data room. "
                "/ Provide a Drive link or upload data room files."
            )

        if has_drive:
            _folder_id, drive_err = parse_drive_folder(drive_url)
            if drive_err:
                return render_error(drive_err)
            source_mode = "drive"
        else:
            drive_url = ""
            source_mode = "upload"

        from app.notify import notify_submission
        from app.tasks import run_scan_job

        job_id = str(uuid.uuid4())
        saved: list[dict] = []
        if source_mode == "upload":
            saved, upload_err = save_job_uploads(job_id, uploads)
            if upload_err:
                return render_error(upload_err)

        combined_contact = legacy_contact_display(
            full_name=full_name,
            email=email,
            phone=phone,
            contact=legacy_contact,
        )
        submission_record = build_submission_record(
            company_name=company_name,
            full_name=full_name,
            email=email,
            phone=phone,
            contact=combined_contact,
            drive_url=drive_url,
            lang=lang,
            context_notes=context_notes,
            source_mode=source_mode,
            upload_file_names=[item["name"] for item in saved],
            upload_folder_id=f"upload:{job_id}" if source_mode == "upload" else None,
        )
        job_timeout = (
            _agent_job_timeout_spec() if is_agent_mode() else "30m"
        )
        job = queue.enqueue(
            run_scan_job,
            drive_url,
            company_name,
            lang,
            context_notes,
            combined_contact,
            full_name,
            email,
            phone,
            source_mode,
            job_timeout=job_timeout,
            result_ttl=86400,
            job_id=job_id,
        )
        persist_submission_on_job(job, submission_record)
        notify_submission(
            company_name=company_name,
            contact=combined_contact,
            full_name=full_name,
            email=email,
            phone=phone,
            source_mode=source_mode,
            drive_url=drive_url,
            job_id=job.id,
            submitted_at=datetime.now(timezone.utc),
        )
        resp = redirect(url_for("job_status", job_id=job.id))
        return attach_ui_lang_cookie(resp, ui_lang)

    @app.route("/api/internal/uploads/<job_id>/<path:stored_name>", methods=["GET"])
    def download_signed_upload(job_id: str, stored_name: str):
        from urllib.parse import unquote

        name = unquote(stored_name)
        try:
            exp = int(request.args.get("exp", "0"))
            sig = request.args.get("sig", "")
        except ValueError:
            return {"error": "invalid exp"}, 400
        if not verify_signed_upload(job_id, name, exp, sig):
            return {"error": "unauthorized"}, 401
        path = resolve_stored_path(job_id, name)
        if path is None:
            return {"error": "not found"}, 404
        return send_file(path, as_attachment=False, download_name=name)

    @app.route("/status/<job_id>/report")
    def job_report_html(job_id: str):
        from app.report_access import (
            report_html_path_from_job,
            resolve_safe_report_path,
        )

        try:
            job = Job.fetch(job_id, connection=redis_conn)
        except Exception:
            return {"error": "not found"}, 404

        status_key = agent_status_key(job, _job_status_label(job.get_status()))
        if status_key != "finished":
            return {"error": "report not ready"}, 403

        rq_result = job.result if job.is_finished else None
        path = report_html_path_from_job(job, rq_result)
        if not path:
            return {"error": "report not available"}, 404
        safe = resolve_safe_report_path(path)
        if safe is None:
            return {"error": "report not available"}, 404
        return send_file(safe, mimetype="text/html; charset=utf-8")

    @app.route("/status/<job_id>")
    def job_status(job_id: str):
        ui_lang = resolve_ui_lang(request)
        try:
            job = Job.fetch(job_id, connection=redis_conn)
        except Exception:
            not_found = (
                "Job no encontrado."
                if ui_lang == "es"
                else "Job not found."
            )
            return (
                _render_form(
                    ui_lang=ui_lang,
                    job_id=job_id,
                    drive_share_hint=_drive_share_hint_html(),
                    status="failed",
                    status_label=(
                        "No se pudo completar"
                        if ui_lang == "es"
                        else "Could not complete"
                    ),
                    status_css="failed",
                    report_link=None,
                    result_lines=[],
                    share_note=None,
                    error=not_found,
                ),
                404,
            )

        sweep_agent_timeouts(redis_conn)
        apply_agent_timeout_for_job(job, redis_conn)
        job.refresh()

        rq_result = job.result if job.is_finished else None
        raw_status = _job_status_label(job.get_status())
        status_key = agent_status_key(job, raw_status if raw_status else "queued")
        result_text = None
        error = agent_error_message(job)

        if error is None and job.is_failed:
            error = _format_job_error(
                str(job.exc_info) if job.exc_info else None,
                job.meta or {},
            )
        if isinstance(rq_result, dict):
            result_text = rq_result.get("summary")

        ctx = build_status_context(
            job,
            job_id=job_id,
            status_key=status_key,
            result_text=result_text,
            error_text=error,
            rq_result=rq_result,
            ui_lang=ui_lang,
        )

        return _render_form(
            ui_lang=ui_lang,
            job_id=job_id,
            drive_share_hint=_drive_share_hint_html(),
            **ctx,
        )

    @app.route("/health")
    def health():
        try:
            redis_conn.ping()
            redis_ok = True
        except Exception:
            redis_ok = False
        ai_mode = "agent" if is_agent_mode() else "inprocess"
        ai_ready = (
            agent_env_configured()
            if is_agent_mode()
            else _inprocess_ai_ready()
        )
        ok = redis_ok and ai_ready
        return {
            "status": "ok" if ok else "degraded",
            "redis": redis_ok,
            "ai_mode": ai_mode,
            "ai_ready": ai_ready,
        }

    @app.route("/api/internal/result/<submission_id>", methods=["POST"])
    def agent_result_callback(submission_id: str):
        if not verify_callback_auth(request.headers.get("Authorization")):
            return {"error": "unauthorized"}, 401

        if not request.is_json:
            return {"error": "expected application/json"}, 400

        body = request.get_json(silent=True)
        if body is None:
            return {"error": "invalid json"}, 400

        try:
            job = Job.fetch(submission_id, connection=redis_conn)
        except Exception:
            return {"error": "job not found"}, 404

        submission = (job.meta or {}).get("submission") or {}
        from app.notify import notify_job_failed, notify_job_finished

        try:
            status_code, payload = process_agent_callback(
                job,
                body,
                submission_id=submission_id,
                lang=submission.get("lang", "es"),
                company_name=submission.get("company_name", "Company"),
                drive_url=submission.get("drive_url", ""),
                redis_conn=redis_conn,
                notify_complete=notify_job_finished,
                notify_failed=notify_job_failed,
            )
            return payload, status_code
        except ValueError as exc:
            return {"error": str(exc)}, 400

    _apply_proxy_and_prefix_middleware(app, application_root)
    return app


app = create_app()


def main():
    app.run(host=APP_HOST, port=APP_PORT, debug=False)


if __name__ == "__main__":
    main()