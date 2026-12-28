"""
app/main.py
Thin HTTP form for submitting data-room scans.
Binds to 127.0.0.1 by default — Caddy terminates TLS at the edge.
"""

from __future__ import annotations

import html as html_module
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
    public_otp_verify_error,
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
from app.submission_meta import build_submission_record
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
    share_email = scanner_config.DATAROOM_SHARE_WITH_EMAIL
    share_account = "la cuenta de servicio de Google de CTH"
    share_account_en = "CTH's Google service account"
    if share_email:
        share_account = f"<strong>{share_email}</strong>"
        share_account_en = f"<strong>{share_email}</strong>"
    return (
        "<h2>Acceso a Google Drive / Google Drive access</h2>"
        "<p><strong>ES:</strong> Comparte la carpeta del data room (enlace "
        "<code>https://drive.google.com/drive/folders/…</code>) con "
        f"{share_account} como <strong>lector</strong>. "
        "No uses enlaces públicos (&laquo;cualquiera con el enlace&raquo;).</p>"
        "<p><strong>EN:</strong> Share the data room folder link "
        "(<code>https://drive.google.com/drive/folders/…</code>) with "
        f"{share_account_en} as <strong>viewer</strong>. "
        "Do not use public &laquo;anyone with the link&raquo; sharing.</p>"
        "<p><strong>ES:</strong> También puedes subir archivos directamente abajo. "
        "<strong>EN:</strong> Or upload files directly below.</p>"
    )


def _inprocess_ai_ready() -> bool:
    if not scanner_config.ANTHROPIC_API_KEY:
        return False
    creds = scanner_config.GOOGLE_APPLICATION_CREDENTIALS
    if not creds:
        return False
    return Path(creds).is_file()


def _scan_job_timeout(source_mode: str) -> str:
    """Agent + Drive dispatches webhook quickly; uploads need full scan budget."""
    if is_agent_mode() and source_mode != "upload":
        return "10m"
    return "30m"


def _auth_panel_html(
    *,
    job_id: str,
    ui_lang: str,
    submitter_email_masked: str | None,
    message: str | None = None,
) -> str:
    es = ui_lang == "es"
    msg_block = (
        f"<p class=\"status-note\">{html_module.escape(message)}</p>" if message else ""
    )
    del submitter_email_masked  # reserved for future operator hints; never show PII here
    email_hint = (
        "<p>"
        + (
            "Introduce el correo que usaste al enviar la solicitud."
            if es
            else "Enter the email address you used when you submitted."
        )
        + "</p>"
    )
    return (
        "<h3>"
        + ("Acceso al informe" if es else "Report access")
        + "</h3>"
        + msg_block
        + email_hint
        + "<form method=\"post\" action=\""
        + url_for("request_report_code", job_id=job_id)
        + "\" class=\"auth-form\">"
        + "<label>"
        + ("Correo" if es else "Email")
        + ' <input name="email" type="email" required autocomplete="email"></label>'
        + "<button type=\"submit\" class=\"btn-secondary\">"
        + ("Enviar código" if es else "Send code")
        + "</button></form>"
        + "<form method=\"post\" action=\""
        + url_for("verify_report_code", job_id=job_id)
        + "\" class=\"auth-form\">"
        + "<label>"
        + ("Correo" if es else "Email")
        + ' <input name="email" type="email" required autocomplete="email"></label>'
        + "<label>"
        + ("Código" if es else "Code")
        + ' <input name="code" inputmode="numeric" pattern="[0-9]{6}" required></label>'
        + "<button type=\"submit\" class=\"btn-primary\">"
        + ("Verificar" if es else "Verify")
        + "</button></form>"
        + "<details><summary>"
        + ("Revisor CTH" if es else "CTH reviewer")
        + "</summary>"
        + "<form method=\"post\" action=\""
        + url_for("cth_report_login", job_id=job_id)
        + "\" class=\"auth-form\">"
        + "<label>Token <input name=\"cth_token\" type=\"password\" autocomplete=\"off\"></label>"
        + "<button type=\"submit\" class=\"btn-secondary\">"
        + ("Acceso CTH" if es else "CTH access")
        + "</button></form></details>"
    )


def _lang_toggle_urls(endpoint: str, **kwargs: str) -> dict[str, str]:
    return {
        "lang_href_es": lang_toggle_href(endpoint, "es", **kwargs),
        "lang_href_en": lang_toggle_href(endpoint, "en", **kwargs),
    }


def _render_form(**kwargs):
    from scanner import config as scanner_config

    ui_lang = kwargs.get("ui_lang") or resolve_ui_lang(request)
    if ui_lang not in ("es", "en"):
        ui_lang = "es"
    kwargs["ui_lang"] = ui_lang
    kwargs.setdefault(
        "privacy_authorization_required",
        scanner_config.privacy_authorization_required(),
    )
    kwargs.setdefault(
        "privacy_notice_url", scanner_config.DATAROOM_PRIVACY_NOTICE_URL
    )
    kwargs.setdefault("nda_gate_enabled", scanner_config.nda_gate_enabled())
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
    from app.report_auth import assert_report_access_ready, flask_secret_bytes

    scanner_config.assert_upload_signing_ready()
    scanner_config.assert_privacy_authorization_ready()
    assert_report_access_ready()
    application_root = scanner_config.APPLICATION_ROOT
    app = Flask(__name__, static_folder="static", static_url_path="/static")
    app.secret_key = flask_secret_bytes()
    app.config["MAX_CONTENT_LENGTH"] = scanner_config.MAX_UPLOAD_BYTES
    app.config["SESSION_COOKIE_HTTPONLY"] = True
    app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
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

        from app.privacy_consent import build_privacy_fields, validate_privacy_authorization

        privacy_err = validate_privacy_authorization(request.form, ui_lang=ui_lang)
        if privacy_err:
            return render_error(privacy_err)
        privacy_fields = build_privacy_fields(request.form)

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
            folder_id, drive_err = parse_drive_folder(drive_url)
            if drive_err:
                return render_error(drive_err)
            from scanner.drive_access_guard import (
                DriveAccessCheckError,
                assert_drive_not_publicly_shared,
            )

            try:
                assert_drive_not_publicly_shared(folder_id)
            except FileNotFoundError:
                if scanner_config.is_production():
                    from scanner.drive_access_guard import credentials_unavailable_error

                    return render_error(credentials_unavailable_error().bilingual_message())
                logger.info(
                    "Drive credentials unavailable on web — deferring permission check"
                )
            except DriveAccessCheckError as exc:
                return render_error(exc.bilingual_message())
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
            privacy_authorization_at=privacy_fields.get("privacy_authorization_at"),
            privacy_notice_version=privacy_fields.get("privacy_notice_version"),
            marketing_consent=privacy_fields.get("marketing_consent"),
        )
        if privacy_fields.get("privacy_authorization_at"):
            from app.privacy_authorization_store import persist_authorization_record

            try:
                persist_authorization_record(
                    redis_conn,
                    job_id,
                    {
                        **privacy_fields,
                        "company_name": company_name,
                        "email": email,
                    },
                )
            except Exception:
                logging.getLogger(__name__).exception(
                    "Failed to persist privacy authorization before enqueue job_id=%s",
                    job_id,
                )
                return render_error(
                    "No pudimos registrar tu autorización. Intenta de nuevo. "
                    "/ We could not record your authorization. Please try again."
                )

        job_timeout = _scan_job_timeout(source_mode)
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
            meta={"submission": submission_record},
        )
        from app.growth_desk import on_submission_enqueued

        on_submission_enqueued(job)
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
        from app.report_auth import may_view_report, report_security_headers

        try:
            job = Job.fetch(job_id, connection=redis_conn)
        except Exception:
            return {"error": "not found"}, 404

        status_key = agent_status_key(job, _job_status_label(job.get_status()))
        if status_key not in ("finished", "pending_review"):
            return {"error": "report not ready"}, 403
        if not may_view_report(job, job_id):
            return {"error": "unauthorized"}, 401

        rq_result = job.result if job.is_finished else None
        path = report_html_path_from_job(job, rq_result)
        if not path:
            return {"error": "report not available"}, 404
        safe = resolve_safe_report_path(path)
        if safe is None:
            return {"error": "report not available"}, 404
        resp = make_response(send_file(safe, mimetype="text/html; charset=utf-8"))
        return report_security_headers(resp)

    @app.route("/status/<job_id>/auth/request", methods=["POST"])
    def request_report_code(job_id: str):
        from app.notify import notify_report_access_code
        from app.report_auth import (
            generate_otp_code,
            otp_resend_allowed,
            report_access_configured,
            store_otp,
        )

        ui_lang = resolve_ui_lang(request)
        if not report_access_configured():
            return redirect(url_for("job_status", job_id=job_id, ui_lang=ui_lang))
        try:
            job = Job.fetch(job_id, connection=redis_conn)
        except Exception:
            return redirect(url_for("job_status", job_id=job_id, ui_lang=ui_lang))

        from app.report_auth import is_cth_reviewer_email, submitter_email

        email = request.form.get("email", "").strip().lower()
        submitter = submitter_email(job)
        allowed = (submitter and email == submitter) or is_cth_reviewer_email(email)
        code = generate_otp_code()
        if allowed and otp_resend_allowed(redis_conn, job_id, email):
            if store_otp(redis_conn, job_id, email, code):
                notify_report_access_code(to_email=email, job_id=job_id, code=code)
        msg_es = "Si el correo coincide con la solicitud, enviamos un código."
        msg_en = "If the email matches this submission, we sent a code."
        panel = _auth_panel_html(
            job_id=job_id,
            ui_lang=ui_lang,
            submitter_email_masked=None,
            message=msg_es if ui_lang == "es" else msg_en,
        )
        ctx = build_status_context(
            job,
            job_id=job_id,
            status_key=agent_status_key(job, _job_status_label(job.get_status())),
            result_text=None,
            error_text=None,
            rq_result=job.result if job.is_finished else None,
            ui_lang=ui_lang,
            access_granted=False,
            report_auth_required=True,
            auth_panel=panel,
        )
        return _render_form(
            ui_lang=ui_lang,
            job_id=job_id,
            drive_share_hint=_drive_share_hint_html(),
            **ctx,
        )

    @app.route("/status/<job_id>/auth/verify", methods=["POST"])
    def verify_report_code(job_id: str):
        from app.report_auth import (
            authenticate_cth_otp,
            authenticate_founder_otp,
            is_cth_reviewer_email,
            may_view_report,
            report_access_configured,
        )

        ui_lang = resolve_ui_lang(request)
        if not report_access_configured():
            return redirect(url_for("job_status", job_id=job_id, ui_lang=ui_lang))
        try:
            job = Job.fetch(job_id, connection=redis_conn)
        except Exception:
            return redirect(url_for("job_status", job_id=job_id, ui_lang=ui_lang))

        email = request.form.get("email", "").strip().lower()
        code = request.form.get("code", "").strip()
        ok, _err = authenticate_founder_otp(
            redis_conn, job, job_id=job_id, email=email, code=code
        )
        if not ok and is_cth_reviewer_email(email):
            ok, _err = authenticate_cth_otp(
                redis_conn, job_id=job_id, email=email, code=code
            )
        if ok:
            return redirect(url_for("job_status", job_id=job_id, ui_lang=ui_lang))
        panel = _auth_panel_html(
            job_id=job_id,
            ui_lang=ui_lang,
            submitter_email_masked=None,
            message=public_otp_verify_error(ui_lang=ui_lang),
        )
        ctx = build_status_context(
            job,
            job_id=job_id,
            status_key=agent_status_key(job, _job_status_label(job.get_status())),
            result_text=None,
            error_text=None,
            rq_result=job.result if job.is_finished else None,
            ui_lang=ui_lang,
            access_granted=may_view_report(job, job_id),
            report_auth_required=True,
            auth_panel=panel,
        )
        return _render_form(
            ui_lang=ui_lang,
            job_id=job_id,
            drive_share_hint=_drive_share_hint_html(),
            **ctx,
        )

    @app.route("/status/<job_id>/auth/cth", methods=["POST"])
    def cth_report_login(job_id: str):
        from app.report_auth import authenticate_cth_token, report_access_configured

        ui_lang = resolve_ui_lang(request)
        if not report_access_configured():
            return redirect(url_for("job_status", job_id=job_id, ui_lang=ui_lang))
        token = request.form.get("cth_token", "")
        ok, _err = authenticate_cth_token(job_id=job_id, token=token)
        return redirect(url_for("job_status", job_id=job_id, ui_lang=ui_lang))

    @app.route("/status/<job_id>/release", methods=["POST"])
    def release_report_browser(job_id: str):
        from app.report_auth import (
            ROLE_CTH,
            cth_identity_from_request,
            report_access_configured,
            session_role_for_job,
            verify_form_csrf,
        )
        from app.report_release import is_report_released, release_report_for_job

        ui_lang = resolve_ui_lang(request)
        if not report_access_configured():
            return redirect(url_for("job_status", job_id=job_id, ui_lang=ui_lang))
        if not verify_form_csrf(
            request.form.get("csrf_token"),
            job_id=job_id,
            action="release",
        ):
            return redirect(url_for("job_status", job_id=job_id, ui_lang=ui_lang))
        if session_role_for_job(job_id) != ROLE_CTH:
            return redirect(url_for("job_status", job_id=job_id, ui_lang=ui_lang))
        reviewer = cth_identity_from_request(request, job_id)
        if not reviewer:
            return redirect(url_for("job_status", job_id=job_id, ui_lang=ui_lang))
        try:
            job = Job.fetch(job_id, connection=redis_conn)
        except Exception:
            return redirect(url_for("job_status", job_id=job_id, ui_lang=ui_lang))
        if is_report_released(job):
            return redirect(url_for("job_status", job_id=job_id, ui_lang=ui_lang))
        try:
            release_report_for_job(job, reviewer=reviewer)
        except ValueError:
            return redirect(url_for("job_status", job_id=job_id, ui_lang=ui_lang))
        return redirect(url_for("job_status", job_id=job_id, ui_lang=ui_lang))

    @app.route("/api/internal/review/<job_id>/confirm-nda", methods=["POST"])
    def confirm_nda_api(job_id: str):
        from app.report_auth import cth_identity_from_request, verify_cth_bearer
        from app.submission_gates import confirm_nda_for_job
        from app.tasks import enqueue_scan_from_submission

        if not verify_cth_bearer(request):
            identity = cth_identity_from_request(request, job_id)
            if not identity:
                return {"error": "unauthorized"}, 401
        try:
            job = Job.fetch(job_id, connection=redis_conn)
        except Exception:
            return {"error": "not found"}, 404
        reviewer = (
            cth_identity_from_request(request, job_id) or "bearer-token"
        )
        try:
            payload = confirm_nda_for_job(job, reviewer=reviewer)
        except ValueError as exc:
            return {"error": str(exc)}, 400
        enqueue_scan_from_submission(queue, job)
        payload["scan_requeued"] = True
        return payload, 200

    @app.route("/status/<job_id>/confirm-nda", methods=["POST"])
    def confirm_nda_browser(job_id: str):
        from app.report_auth import (
            ROLE_CTH,
            cth_identity_from_request,
            report_access_configured,
            session_role_for_job,
            verify_form_csrf,
        )
        from app.submission_gates import confirm_nda_for_job, scan_hold_status_key
        from app.tasks import enqueue_scan_from_submission

        ui_lang = resolve_ui_lang(request)
        if not report_access_configured():
            return redirect(url_for("job_status", job_id=job_id, ui_lang=ui_lang))
        if not verify_form_csrf(
            request.form.get("csrf_token"),
            job_id=job_id,
            action="confirm_nda",
        ):
            return redirect(url_for("job_status", job_id=job_id, ui_lang=ui_lang))
        if session_role_for_job(job_id) != ROLE_CTH:
            return redirect(url_for("job_status", job_id=job_id, ui_lang=ui_lang))
        reviewer = cth_identity_from_request(request, job_id)
        if not reviewer:
            return redirect(url_for("job_status", job_id=job_id, ui_lang=ui_lang))
        try:
            job = Job.fetch(job_id, connection=redis_conn)
        except Exception:
            return redirect(url_for("job_status", job_id=job_id, ui_lang=ui_lang))
        if scan_hold_status_key(job) != "awaiting_nda":
            return redirect(url_for("job_status", job_id=job_id, ui_lang=ui_lang))
        try:
            confirm_nda_for_job(job, reviewer=reviewer)
        except ValueError:
            return redirect(url_for("job_status", job_id=job_id, ui_lang=ui_lang))
        enqueue_scan_from_submission(queue, job)
        return redirect(url_for("job_status", job_id=job_id, ui_lang=ui_lang))

    @app.route("/api/internal/review/<job_id>/release", methods=["POST"])
    def release_report(job_id: str):
        from app.report_auth import cth_identity_from_request, verify_cth_bearer
        from app.report_release import release_report_for_job

        if not verify_cth_bearer(request):
            identity = cth_identity_from_request(request, job_id)
            if not identity:
                return {"error": "unauthorized"}, 401
        try:
            job = Job.fetch(job_id, connection=redis_conn)
        except Exception:
            return {"error": "not found"}, 404
        reviewer = (
            cth_identity_from_request(request, job_id) or "bearer-token"
        )
        try:
            payload = release_report_for_job(job, reviewer=reviewer)
        except ValueError as exc:
            return {"error": str(exc)}, 400
        return payload, 200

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

        from app.report_auth import may_view_report, report_access_configured

        access_granted = may_view_report(job, job_id)
        auth_required = report_access_configured() and not access_granted
        auth_panel = None
        if auth_required:
            auth_panel = _auth_panel_html(
                job_id=job_id,
                ui_lang=ui_lang,
                submitter_email_masked=None,
            )
        ctx = build_status_context(
            job,
            job_id=job_id,
            status_key=status_key,
            result_text=result_text,
            error_text=error,
            rq_result=rq_result,
            ui_lang=ui_lang,
            access_granted=access_granted,
            report_auth_required=auth_required,
            auth_panel=auth_panel,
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