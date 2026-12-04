"""
app/ui.py
CleantechHUB-branded HTML shell for the dataroom scanner form and status page.
"""

FORM_HTML = """<!DOCTYPE html>
<html lang="es">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <title>CleantechHUB · Data Room Scanner</title>
  <link rel="preconnect" href="https://fonts.googleapis.com">
  <link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
  <link href="https://fonts.googleapis.com/css2?family=Open+Sans:wght@400;600;700&family=PT+Sans:wght@400;700&display=swap" rel="stylesheet">
  <style>
    :root {
      --cth-deep-blue: #0C498A;
      --cth-light-cyan: #B2EEFA;
      --cth-light-green: #9DC384;
      --cth-forest-green: #669348;
      --cth-sky-blue: #69B5FA;
      --cth-white: #ffffff;
      --cth-text: #0C498A;
      --cth-border: #69B5FA;
    }
    * { box-sizing: border-box; margin: 0; padding: 0; }
    body {
      font-family: "Open Sans", "PT Sans", sans-serif;
      background: var(--cth-light-cyan);
      color: var(--cth-text);
      line-height: 1.55;
      min-height: 100vh;
    }
    .site-header {
      background: var(--cth-deep-blue);
      color: var(--cth-white);
      padding: 18px 20px;
      text-align: center;
    }
    .site-header .brand {
      font-family: "PT Sans", "Open Sans", sans-serif;
      font-size: 1.15rem;
      font-weight: 700;
      letter-spacing: 0.02em;
    }
    .page { max-width: 600px; margin: 0 auto; padding: 28px 20px 40px; }
    h1.page-title {
      font-size: 1.35rem;
      color: var(--cth-deep-blue);
      margin-bottom: 6px;
    }
    .subtitle { color: var(--cth-forest-green); font-size: 0.95rem; margin-bottom: 22px; }
    label {
      display: block; font-weight: 600; font-size: 0.85rem;
      margin-bottom: 6px; color: var(--cth-deep-blue);
    }
    input, select, textarea, button {
      font-family: "Open Sans", "PT Sans", sans-serif;
    }
    input, select, textarea {
      width: 100%; padding: 10px 12px;
      border: 2px solid var(--cth-sky-blue);
      border-radius: 8px; font-size: 0.95rem; margin-bottom: 16px;
      background: var(--cth-white); color: var(--cth-deep-blue);
    }
    input:focus, select:focus, textarea:focus {
      outline: 3px solid var(--cth-sky-blue);
      outline-offset: 1px;
      border-color: var(--cth-deep-blue);
    }
    textarea { min-height: 88px; resize: vertical; }
    .btn-primary {
      display: inline-block;
      background: var(--cth-deep-blue);
      color: var(--cth-white);
      border: 2px solid var(--cth-deep-blue);
      padding: 12px 24px;
      border-radius: 8px;
      font-size: 1rem;
      font-weight: 700;
      cursor: pointer;
      width: 100%;
      text-align: center;
      text-decoration: none;
    }
    .btn-primary:hover { background: var(--cth-forest-green); border-color: var(--cth-forest-green); }
    .btn-primary:focus-visible {
      outline: 3px solid var(--cth-sky-blue);
      outline-offset: 2px;
    }
    .btn-primary:disabled {
      opacity: 0.55;
      cursor: not-allowed;
      background: var(--cth-deep-blue);
    }
    .btn-secondary {
      display: inline-block;
      margin-top: 12px;
      color: var(--cth-deep-blue);
      font-weight: 600;
      text-decoration: underline;
      text-underline-offset: 3px;
    }
    .btn-secondary:hover { color: var(--cth-forest-green); }
    .btn-secondary:focus-visible {
      outline: 3px solid var(--cth-sky-blue);
      outline-offset: 2px;
    }
    .card {
      margin-top: 20px; padding: 18px; border-radius: 10px;
      background: var(--cth-white);
      border: 2px solid var(--cth-sky-blue);
    }
    .card h2 { font-size: 1rem; margin-bottom: 10px; color: var(--cth-deep-blue); }
    .badge {
      display: inline-block; padding: 3px 12px; border-radius: 999px;
      font-size: 0.8rem; font-weight: 700;
    }
    .badge-queued { background: var(--cth-sky-blue); color: var(--cth-deep-blue); }
    .badge-started { background: var(--cth-light-cyan); color: var(--cth-deep-blue); border: 1px solid var(--cth-sky-blue); }
    .badge-finished { background: var(--cth-light-green); color: var(--cth-deep-blue); }
    .badge-failed { background: var(--cth-forest-green); color: var(--cth-white); }
    .form-error {
      margin-bottom: 16px; padding: 12px 14px; border-radius: 8px;
      background: var(--cth-white);
      border: 2px solid var(--cth-deep-blue);
      color: var(--cth-deep-blue);
      font-size: 0.9rem;
      font-weight: 600;
    }
    .share-hint {
      margin-bottom: 16px; padding: 12px 14px; border-radius: 8px;
      background: var(--cth-white);
      border: 2px solid var(--cth-light-green);
      font-size: 0.85rem;
      color: var(--cth-deep-blue);
    }
    .share-hint h2 { font-size: 0.9rem; margin-bottom: 8px; color: var(--cth-deep-blue); }
    .report-actions { margin: 14px 0 8px; }
    .report-actions .btn-primary { width: auto; min-width: 12rem; }
    .result-lines { margin: 10px 0 0; padding-left: 1.2rem; font-size: 0.9rem; }
    .result-lines li { margin-bottom: 4px; }
    .status-note { margin-top: 10px; font-size: 0.85rem; color: var(--cth-forest-green); font-weight: 600; }
    .status-error { color: var(--cth-deep-blue); font-weight: 700; margin-top: 10px; }
    code { font-size: 0.85em; background: var(--cth-light-cyan); padding: 2px 6px; border-radius: 4px; }
    .site-footer {
      margin-top: 36px;
      text-align: center;
      font-size: 0.8rem;
      color: var(--cth-deep-blue);
    }
    .site-footer .tagline {
      margin-top: 6px;
      font-style: italic;
      font-weight: 600;
      color: var(--cth-forest-green);
    }
  </style>
</head>
<body>
  <header class="site-header">
    <p class="brand">CleantechHUB · Data Room Scanner</p>
  </header>
  <main class="page">
    <h1 class="page-title">Informe de due diligence</h1>
    <p class="subtitle">Escaneo automatizado del data room — HTML + PDF</p>

    {% if form_error %}
    <div class="form-error" role="alert">{{ form_error }}</div>
    {% endif %}

    {% if drive_share_hint %}
    <div class="share-hint" role="note">{{ drive_share_hint|safe }}</div>
    {% endif %}

    {% if not job_id %}
    <form method="POST" action="{{ url_for('submit_scan') }}" novalidate>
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
        <option value="es"{% if (lang or 'es') == 'es' %} selected{% endif %}>Español</option>
        <option value="en"{% if lang == 'en' %} selected{% endif %}>English</option>
      </select>

      <label for="context_notes">Contexto adicional (opcional)</label>
      <textarea id="context_notes" name="context_notes"
        placeholder="Ronda, etapa, notas del founder...">{{ context_notes or '' }}</textarea>

      <button type="submit" class="btn-primary">Iniciar escaneo</button>
    </form>
    {% else %}
    <p><a class="btn-secondary" href="{{ url_for('index') }}">← Nuevo escaneo</a></p>
    {% endif %}

    {% if job_id %}
    <section class="card status" aria-live="polite">
      <h2>Estado del escaneo</h2>
      <p>Job ID: <code>{{ job_id }}</code>
        <span class="badge badge-{{ status_css }}">{{ status_label }}</span>
      </p>
      {% if report_link %}
      <div class="report-actions">
        <a class="btn-primary" href="{{ report_link }}" rel="noopener noreferrer" target="_blank">Open your report</a>
      </div>
      {% endif %}
      {% if result_lines %}
      <ul class="result-lines">
        {% for line in result_lines %}<li>{{ line }}</li>{% endfor %}
      </ul>
      {% endif %}
      {% if share_note %}
      <p class="status-note" role="status">{{ share_note }}</p>
      {% endif %}
      {% if error %}
      <p class="status-error">{{ error }}</p>
      {% endif %}
      <p><a class="btn-secondary" href="{{ url_for('job_status', job_id=job_id) }}">Actualizar estado</a></p>
    </section>
    {% endif %}

    <footer class="site-footer">
      CLEANTECHHUB INTERNATIONAL S.L.
      <p class="tagline">Inspira. Actúa. Transforma.</p>
    </footer>
  </main>
</body>
</html>"""