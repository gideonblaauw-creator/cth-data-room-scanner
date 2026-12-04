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

from flask import Flask, redirect, render_template_string, request, url_for
from werkzeug.exceptions import RequestEntityTooLarge
from redis import Redis
from rq import Queue
from rq.job import Job
from werkzeug.middleware.proxy_fix import ProxyFix

from app.agent import (
    agent_error_message,
    agent_result_summary,
    agent_status_for_display,
    agent_env_configured,
    apply_agent_timeout_for_job,
    is_agent_mode,
    process_agent_callback,
    sweep_agent_timeouts,
    verify_callback_auth,
)
from app.wsgi import ScriptNameMiddleware
from scanner import config as scanner_config
from scanner.config import APP_HOST, APP_PORT, REDIS_URL, RQ_QUEUE_NAME
from scanner.crawl import parse_drive_folder

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

FORM_HTML = """<!DOCTYPE html>
<html lang="es">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <title>CTH Data Room Scanner</title>
  <style>
    :root {
      --cth-primary: #2D6A4F;
      --cth-dark: #1B4332;
      --cth-light: #f8faf9;
      --border: #e2e8f0;
    }
    * { box-sizing: border-box; margin: 0; padding: 0; }
    body {
      font-family: "Segoe UI", Inter, -apple-system, sans-serif;
      background: var(--cth-light);
      color: #1a1a1a;
      line-height: 1.5;
      padding: 40px 20px;
    }
    .container { max-width: 560px; margin: 0 auto; }
    h1 { font-size: 1.5rem; color: var(--cth-dark); margin-bottom: 4px; }
    .subtitle { color: #718096; font-size: 0.9rem; margin-bottom: 28px; }
    label { display: block; font-weight: 600; font-size: 0.85rem; margin-bottom: 6px; }
    input, select, textarea {
      width: 100%; padding: 10px 12px; border: 1px solid var(--border);
      border-radius: 8px; font-size: 0.95rem; margin-bottom: 16px;
    }
    textarea { min-height: 80px; resize: vertical; }
    button {
      background: var(--cth-primary); color: #fff; border: none;
      padding: 12px 24px; border-radius: 8px; font-size: 1rem;
      font-weight: 600; cursor: pointer; width: 100%;
    }
    button:hover { background: var(--cth-dark); }
    .status { margin-top: 24px; padding: 16px; border-radius: 8px; background: #fff;
      border: 1px solid var(--border); }
    .status h2 { font-size: 1rem; margin-bottom: 8px; }
    .status pre { font-size: 0.85rem; white-space: pre-wrap; }
    .badge { display: inline-block; padding: 2px 10px; border-radius: 12px;
      font-size: 0.8rem; font-weight: 600; }
    .badge-queued { background: #FEF3C7; color: #92400E; }
    .badge-started { background: #DBEAFE; color: #1E40AF; }
    .badge-finished { background: #D8F3DC; color: #1B4332; }
    .badge-failed { background: #FEE2E2; color: #991B1B; }
    .form-error {
      margin-bottom: 16px; padding: 12px 14px; border-radius: 8px;
      background: #FEE2E2; color: #991B1B; font-size: 0.9rem;
    }
    .share-hint {
      margin-bottom: 16px; padding: 12px 14px; border-radius: 8px;
      background: #fff; border: 1px solid var(--border); font-size: 0.85rem;
      color: #4a5568;
    }
    .share-hint h2 { font-size: 0.9rem; margin-bottom: 8px; color: var(--cth-dark); }
    footer { margin-top: 40px; text-align: center; font-size: 0.75rem; color: #a0aec0; }
  </style>
</head>
<body>
  <div class="container">
    <h1>CTH Data Room Scanner</h1>
    <p class="subtitle">Informe de due diligence automatizado — HTML + PDF</p>

    {% if form_error %}
    <div class="form-error" role="alert">{{ form_error }}</div>
    {% endif %}

    {% if drive_share_hint %}
    <div class="share-hint" role="note">{{ drive_share_hint|safe }}</div>
    {% endif %}

    <form method="POST" action="{{ url_for('submit_scan') }}">
      <label for="drive_url">Enlace carpeta Google Drive</label>
      <input type="url" id="drive_url" name="drive_url" required
        placeholder="https://drive.google.com/drive/folders/..."
        value="{{ drive_url or '' }}">

      <label for="company_name">Nombre de la empresa</label>
      <input type="text" id="company_name" name="company_name" required
        value="{{ company_name or '' }}">

      <label for="contact">Contacto (email o nombre)</label>
      <input type="text" id="contact" name="contact"
        placeholder="founder@empresa.com"
        value="{{ contact or '' }}">

      <label for="lang">Idioma del informe</label>
      <select id="lang" name="lang">
        <option value="es" selected>Español</option>
        <option value="en">English</option>
      </select>

      <label for="context_notes">Contexto adicional (opcional)</label>
      <textarea id="context_notes" name="context_notes"
        placeholder="Ronda, etapa, notas del founder..."></textarea>

      <button type="submit">Iniciar escaneo</button>
    </form>

    {% if job_id %}
    <div class="status">
      <h2>Estado del escaneo</h2>
      <p>Job ID: <code>{{ job_id }}</code>
        <span class="badge badge-{{ status }}">{{ status }}</span>
      </p>
      {% if result %}
      <pre>{{ result }}</pre>
      {% endif %}
      {% if error %}
      <pre style="color:#991B1B">{{ error }}</pre>
      {% endif %}
      <p style="margin-top:12px"><a href="{{ url_for('job_status', job_id=job_id) }}">Actualizar estado</a></p>
    </div>
    {% endif %}

    <footer>CTH Growth Services &middot; CLEANTECHHUB INTERNATIONAL S.L.</footer>
  </div>
</body>
</html>"""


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
    application_root = scanner_config.APPLICATION_ROOT
    app = Flask(__name__)
    app.config["MAX_CONTENT_LENGTH"] = scanner_config.MAX_UPLOAD_BYTES
    if application_root:
        app.config["APPLICATION_ROOT"] = application_root

    redis_conn = Redis.from_url(REDIS_URL)
    queue = Queue(RQ_QUEUE_NAME, connection=redis_conn)
    app.extensions["redis"] = redis_conn
    app.extensions["queue"] = queue

    @app.errorhandler(RequestEntityTooLarge)
    def handle_request_too_large(_exc: RequestEntityTooLarge):
        return (
            render_template_string(
                FORM_HTML,
                form_error=(
                    "La solicitud es demasiado grande (máx. "
                    f"{scanner_config.MAX_UPLOAD_BYTES // 1024} KB). Reduce el texto del formulario."
                ),
            ),
            413,
        )

    @app.route("/", methods=["GET"])
    def index():
        return render_template_string(
            FORM_HTML, drive_share_hint=_drive_share_hint_html()
        )

    @app.route("/scan", methods=["POST"])
    def submit_scan():
        drive_url = request.form.get("drive_url", "").strip()
        company_name = request.form.get("company_name", "").strip()
        contact = request.form.get("contact", "").strip()
        lang = request.form.get("lang", "es")
        context_notes = request.form.get("context_notes", "").strip()

        form_ctx = {
            "drive_url": drive_url,
            "company_name": company_name,
            "contact": contact,
        }

        if not drive_url or not company_name:
            return render_template_string(
                FORM_HTML,
                form_error="Indica el enlace de Drive y el nombre de la empresa.",
                **form_ctx,
            )

        _folder_id, drive_err = parse_drive_folder(drive_url)
        if drive_err:
            return render_template_string(
                FORM_HTML,
                form_error=drive_err,
                **form_ctx,
            )

        from app.notify import notify_submission
        from app.tasks import run_scan_job

        job_id = str(uuid.uuid4())
        job_timeout = (
            _agent_job_timeout_spec() if is_agent_mode() else "30m"
        )
        job = queue.enqueue(
            run_scan_job,
            drive_url,
            company_name,
            lang,
            context_notes,
            contact,
            job_timeout=job_timeout,
            result_ttl=86400,
            job_id=job_id,
        )
        contact_for_mail = contact or context_notes
        notify_submission(
            company_name=company_name,
            contact=contact_for_mail,
            drive_url=drive_url,
            job_id=job.id,
            submitted_at=datetime.now(timezone.utc),
        )
        return redirect(url_for("job_status", job_id=job.id))

    @app.route("/status/<job_id>")
    def job_status(job_id: str):
        try:
            job = Job.fetch(job_id, connection=redis_conn)
        except Exception:
            return render_template_string(
                FORM_HTML, job_id=job_id, status="failed", error="Job not found"
            )

        sweep_agent_timeouts(redis_conn)
        apply_agent_timeout_for_job(job, redis_conn)
        job.refresh()

        agent_ui = agent_status_for_display(job)
        status = agent_ui or _job_status_label(job.get_status())
        result = agent_result_summary(job)
        error = agent_error_message(job)

        if result is None and error is None:
            if job.is_finished and not agent_ui:
                rq_result = job.result
                if isinstance(rq_result, dict):
                    result = rq_result.get("summary", str(rq_result))
                elif rq_result is not None:
                    result = str(rq_result)
            elif job.is_failed:
                error = _format_job_error(
                    str(job.exc_info) if job.exc_info else None,
                    job.meta or {},
                )

        return render_template_string(
            FORM_HTML, job_id=job_id, status=status, result=result, error=error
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