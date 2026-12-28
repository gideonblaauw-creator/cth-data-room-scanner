"""
app/ui.py
CleantechHUB-branded HTML shell for the dataroom scanner form and status page.
"""

FORM_HTML = """<!DOCTYPE html>
<html lang="{{ ui_lang or 'es' }}">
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
    .site-header { position: relative; color: var(--cth-white); }
    .hero-photo {
      display: block;
      width: 100%;
      height: clamp(140px, 28vw, 220px);
      object-fit: cover;
    }
    .header-overlay {
      position: absolute;
      top: 0;
      left: 0;
      right: 0;
      display: flex;
      align-items: flex-start;
      justify-content: space-between;
      gap: 12px;
      padding: 12px 16px;
      pointer-events: none;
    }
    .header-overlay > * { pointer-events: auto; }
    .logo-shield {
      display: inline-flex;
      align-items: center;
      padding: 10px 14px;
      border-radius: 10px;
      background: var(--cth-deep-blue);
      border: 2px solid var(--cth-light-cyan);
    }
    .logo-shield img.cth-logo {
      height: 32px;
      width: auto;
      max-width: min(220px, 42vw);
      object-fit: contain;
    }
    .lang-toggle {
      display: flex;
      gap: 6px;
      align-items: center;
      padding: 6px 8px;
      border-radius: 10px;
      background: rgba(255, 255, 255, 0.95);
      border: 2px solid var(--cth-light-cyan);
      font-size: 0.8rem;
    }
    .lang-toggle a {
      color: var(--cth-deep-blue);
      font-weight: 700;
      text-decoration: none;
      padding: 4px 10px;
      border-radius: 6px;
      border: 2px solid transparent;
    }
    .lang-toggle a.active {
      border-color: var(--cth-deep-blue);
      background: var(--cth-light-cyan);
    }
    .lang-toggle a:focus-visible {
      outline: 3px solid var(--cth-sky-blue);
      outline-offset: 2px;
    }
    .header-title-bar {
      background: var(--cth-deep-blue);
      color: var(--cth-white);
      text-align: center;
      padding: 12px 16px;
      font-weight: 700;
      font-size: 0.95rem;
      letter-spacing: 0.02em;
    }
    .source-tabs { display: flex; gap: 10px; margin-bottom: 14px; }
    .source-tabs label {
      flex: 1;
      margin: 0;
      padding: 10px;
      border-radius: 8px;
      border: 2px solid var(--cth-sky-blue);
      background: var(--cth-white);
      cursor: pointer;
      text-align: center;
      font-size: 0.85rem;
    }
    .source-tabs input { display: none; }
    .source-tabs input:checked + span { font-weight: 700; }
    .source-panel { display: none; }
    .source-panel.active { display: block; }
    .field-hint { font-size: 0.78rem; font-weight: 400; color: var(--cth-forest-green); margin: -10px 0 12px; }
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
    .site-footer .photo-credit {
      margin-top: 14px;
      font-size: 0.72rem;
      line-height: 1.45;
      color: var(--cth-forest-green);
      max-width: 36rem;
      margin-left: auto;
      margin-right: auto;
    }
    .site-footer .photo-credit a {
      color: var(--cth-deep-blue);
      font-weight: 600;
    }
  </style>
</head>
<body>
  <header class="site-header">
    <img class="hero-photo" src="{{ url_for('static', filename='img/hero-colombia.webp') }}" width="1280" height="512" alt="">
    <div class="header-overlay">
      <a class="logo-shield" href="{{ url_for('index', ui_lang=ui_lang or 'es') }}" aria-label="CleantechHUB">
        <img class="cth-logo" src="{{ url_for('static', filename='cth-logo-white.png') }}" width="136" height="36" alt="CleantechHUB">
      </a>
      <nav class="lang-toggle" role="navigation" aria-label="{% if ui_lang == 'en' %}Language{% else %}Idioma{% endif %}">
        <a href="{{ lang_href_es }}" class="{% if (ui_lang or 'es') == 'es' %}active{% endif %}">ES</a>
        <a href="{{ lang_href_en }}" class="{% if ui_lang == 'en' %}active{% endif %}">EN</a>
      </nav>
    </div>
    <p class="header-title-bar">CleantechHUB · Data Room Scanner</p>
  </header>
  <main class="page">
    <h1 class="page-title">{% if ui_lang == 'en' %}Due diligence report{% else %}Informe de due diligence{% endif %}</h1>
    <p class="subtitle">{% if ui_lang == 'en' %}Automated data room scan — HTML + PDF{% else %}Escaneo automatizado del data room — HTML + PDF{% endif %}</p>

    {% if form_error %}
    <div class="form-error" role="alert">{{ form_error }}</div>
    {% endif %}

    {% if drive_share_hint %}
    <div class="share-hint" role="note">{{ drive_share_hint|safe }}</div>
    {% endif %}

    {% if not job_id %}
    <form method="POST" action="{{ url_for('submit_scan') }}" enctype="multipart/form-data" id="scan-form">
      <input type="hidden" name="ui_lang" value="{{ ui_lang or 'es' }}">
      <input type="hidden" name="source_mode" id="source_mode" value="{{ source_mode or 'drive' }}">

      <label for="company_name">{% if ui_lang == 'en' %}Company name{% else %}Nombre de la empresa{% endif %} *</label>
      <input type="text" id="company_name" name="company_name" required autocomplete="organization"
        value="{{ company_name or '' }}">

      <label for="full_name">{% if ui_lang == 'en' %}Full name{% else %}Nombre completo{% endif %} *</label>
      <input type="text" id="full_name" name="full_name" required autocomplete="name"
        value="{{ full_name or '' }}">

      <label for="email">{% if ui_lang == 'en' %}Email{% else %}Correo electrónico{% endif %} *</label>
      <input type="email" id="email" name="email" required autocomplete="email"
        placeholder="{% if ui_lang == 'en' %}founder@company.com{% else %}fundador@empresa.com{% endif %}"
        value="{{ email or '' }}">

      <label for="phone">{% if ui_lang == 'en' %}Phone (optional){% else %}Teléfono (opcional){% endif %}</label>
      <input type="tel" id="phone" name="phone" autocomplete="tel"
        placeholder="+57 300 000 0000"
        pattern="^\+[0-9 ()-]{8,20}$"
        value="{{ phone or '' }}">
      <p class="field-hint">{% if ui_lang == 'en' %}E.164 international format (e.g. +57 300 000 0000){% else %}Formato E.164 internacional (ej. +57 300 000 0000){% endif %}</p>

      <fieldset style="border:none;padding:0;margin:0 0 8px;">
        <legend style="font-weight:700;font-size:0.85rem;margin-bottom:8px;color:var(--cth-deep-blue);">
          {% if ui_lang == 'en' %}Data room source{% else %}Origen del data room{% endif %} *
        </legend>
        <div class="source-tabs">
          <label>
            <input type="radio" name="source_pick" value="drive" {% if (source_mode or 'drive') == 'drive' %}checked{% endif %}>
            <span>{% if ui_lang == 'en' %}Google Drive link{% else %}Enlace Google Drive{% endif %}</span>
          </label>
          <label>
            <input type="radio" name="source_pick" value="upload" {% if source_mode == 'upload' %}checked{% endif %}>
            <span>{% if ui_lang == 'en' %}Upload files{% else %}Subir archivos{% endif %}</span>
          </label>
        </div>
        <div id="panel-drive" class="source-panel {% if (source_mode or 'drive') == 'drive' %}active{% endif %}">
          <label for="drive_url">{% if ui_lang == 'en' %}Google Drive folder link{% else %}Enlace carpeta Google Drive{% endif %}</label>
          <input type="url" id="drive_url" name="drive_url"
            placeholder="https://drive.google.com/drive/folders/..."
            value="{{ drive_url or '' }}">
        </div>
        <div id="panel-upload" class="source-panel {% if source_mode == 'upload' %}active{% endif %}">
          <label for="dataroom_files">{% if ui_lang == 'en' %}Data room files{% else %}Archivos del data room{% endif %}</label>
          <input type="file" id="dataroom_files" name="dataroom_files" multiple
            accept=".pdf,.docx,.xlsx,.pptx,application/pdf,application/vnd.openxmlformats-officedocument.wordprocessingml.document,application/vnd.openxmlformats-officedocument.spreadsheetml.sheet,application/vnd.openxmlformats-officedocument.presentationml.presentation">
          <p class="field-hint">PDF, DOCX, XLSX, PPTX — {% if ui_lang == 'en' %}max{% else %}máx.{% endif %} 25 MB {% if ui_lang == 'en' %}per file{% else %}por archivo{% endif %}</p>
        </div>
      </fieldset>

      <label for="lang">{% if ui_lang == 'en' %}Report language{% else %}Idioma del informe{% endif %}</label>
      <select id="lang" name="lang">
        <option value="es"{% if (lang or 'es') == 'es' %} selected{% endif %}>Español</option>
        <option value="en"{% if lang == 'en' %} selected{% endif %}>English</option>
      </select>

      <label for="context_notes">{% if ui_lang == 'en' %}Additional context (optional){% else %}Contexto adicional (opcional){% endif %}</label>
      <textarea id="context_notes" name="context_notes"
        placeholder="{% if ui_lang == 'en' %}Round, stage, founder notes...{% else %}Ronda, etapa, notas del founder...{% endif %}">{{ context_notes or '' }}</textarea>

      <div class="nda-notice" role="note" style="margin:16px 0;padding:12px 14px;background:var(--cth-sand-50);border-radius:8px;font-size:0.9rem;line-height:1.45;">
        <p style="margin:0 0 8px;"><strong>{% if ui_lang == 'en' %}Confidentiality{% else %}Confidencialidad{% endif %}</strong></p>
        <p style="margin:0 0 6px;">{% if ui_lang == 'en' %}Do not submit a confidential data room until you and CLEANTECHHUB INTERNATIONAL S.L. have signed a mutual NDA.{% else %}No envíes un data room confidencial hasta que tú y CLEANTECHHUB INTERNATIONAL S.L. hayáis firmado un NDA mutuo.{% endif %}</p>
        <p style="margin:0;">{% if ui_lang == 'en' %}In production, scanning starts only after a CTH reviewer confirms the signed NDA.{% else %}En producción, el escaneo comienza solo cuando un revisor CTH confirma el NDA firmado.{% endif %}</p>
      </div>

      {% if privacy_authorization_required %}
      <fieldset class="consent-fieldset" style="border:none;padding:0;margin:16px 0 8px;">
        <legend style="font-weight:700;font-size:0.85rem;margin-bottom:8px;color:var(--cth-deep-blue);">
          {% if ui_lang == 'en' %}Data protection (Colombia — Ley 1581){% else %}Protección de datos (Colombia — Ley 1581){% endif %}
        </legend>
        <label class="consent-label" style="display:flex;gap:8px;align-items:flex-start;margin-bottom:8px;font-weight:400;">
          <input type="checkbox" name="privacy_consent" value="1" required>
          <span>{% if ui_lang == 'en' %}I authorize CLEANTECHHUB INTERNATIONAL S.L. to process my personal data and data room materials for this due diligence scan, as described in the <a href="{{ privacy_notice_url }}" target="_blank" rel="noopener noreferrer">privacy notice</a>.{% else %}Autorizo a CLEANTECHHUB INTERNATIONAL S.L. a tratar mis datos personales y los materiales del data room para este escaneo de due diligence, conforme al <a href="{{ privacy_notice_url }}" target="_blank" rel="noopener noreferrer">aviso de privacidad</a>.{% endif %} *</span>
        </label>
        <label class="consent-label" style="display:flex;gap:8px;align-items:flex-start;font-weight:400;">
          <input type="checkbox" name="marketing_consent" value="1">
          <span>{% if ui_lang == 'en' %}Optional: I agree to receive occasional marketing about CleantechHUB Growth services (see the <a href="{{ privacy_notice_url }}" target="_blank" rel="noopener noreferrer">privacy notice</a>).{% else %}Opcional: acepto recibir comunicaciones comerciales ocasionales sobre servicios CleantechHUB Growth (ver <a href="{{ privacy_notice_url }}" target="_blank" rel="noopener noreferrer">aviso de privacidad</a>).{% endif %}</span>
        </label>
      </fieldset>
      {% endif %}

      <div id="client_form_error" class="form-error" role="alert" hidden></div>
      <button type="submit" class="btn-primary">{% if ui_lang == 'en' %}Start scan{% else %}Iniciar escaneo{% endif %}</button>
    </form>
    <script>
      (function () {
        var form = document.getElementById('scan-form');
        if (!form) return;
        var uiLang = (form.querySelector('input[name="ui_lang"]') || {}).value || 'es';
        var msg = {
          phoneInvalid: {
            es: 'Teléfono no válido (formato E.164, ej. +57 300 000 0000).',
            en: 'Invalid phone (E.164 format, e.g. +57 300 000 0000).'
          },
          phoneDigits: {
            es: 'Teléfono debe tener entre 8 y 15 dígitos.',
            en: 'Phone must have 8–15 digits.'
          },
          bothSources: {
            es: 'Elige solo Drive o solo archivos subidos, no ambos.',
            en: 'Choose either Drive or file upload, not both.'
          }
        };
        function t(key) {
          var block = msg[key] || {};
          return block[uiLang] || block.es || '';
        }
        var clientError = document.getElementById('client_form_error');
        var modeInput = document.getElementById('source_mode');
        var drivePanel = document.getElementById('panel-drive');
        var uploadPanel = document.getElementById('panel-upload');
        var driveUrl = document.getElementById('drive_url');
        var fileInput = document.getElementById('dataroom_files');
        var phoneInput = document.getElementById('phone');
        function normalizePhoneE164(value) {
          return (value || '').replace(/[\s().-]/g, '');
        }
        function phoneClientError(value) {
          var text = (value || '').trim();
          if (!text) return '';
          if (!/^\+[0-9 ()-]{8,20}$/.test(text)) {
            return t('phoneInvalid');
          }
          var normalized = normalizePhoneE164(text);
          if (!normalized.startsWith('+')) {
            return t('phoneInvalid');
          }
          if (!/^\+[1-9]\d{7,14}$/.test(normalized)) {
            return t('phoneInvalid');
          }
          return '';
        }
        function validatePhoneField() {
          if (!phoneInput) return true;
          var err = phoneClientError(phoneInput.value);
          phoneInput.setCustomValidity(err);
          return !err;
        }
        function showClientError(text) {
          if (!clientError) return;
          if (text) {
            clientError.textContent = text;
            clientError.hidden = false;
          } else {
            clientError.textContent = '';
            clientError.hidden = true;
          }
        }
        function hasSelectedFiles() {
          return fileInput && fileInput.files && fileInput.files.length > 0;
        }
        function syncSource() {
          var pick = form.querySelector('input[name="source_pick"]:checked');
          var mode = pick ? pick.value : 'drive';
          modeInput.value = mode;
          drivePanel.classList.toggle('active', mode === 'drive');
          uploadPanel.classList.toggle('active', mode === 'upload');
          driveUrl.required = mode === 'drive';
          fileInput.required = mode === 'upload';
        }
        if (phoneInput) {
          phoneInput.addEventListener('input', validatePhoneField);
          phoneInput.addEventListener('blur', validatePhoneField);
        }
        form.querySelectorAll('input[name="source_pick"]').forEach(function (el) {
          el.addEventListener('change', syncSource);
        });
        form.addEventListener('submit', function (ev) {
          showClientError('');
          var phoneOk = validatePhoneField();
          var driveFilled = driveUrl && driveUrl.value.trim().length > 0;
          var filesFilled = hasSelectedFiles();
          if (driveFilled && filesFilled) {
            ev.preventDefault();
            showClientError(t('bothSources'));
            return;
          }
          if (!phoneOk) {
            ev.preventDefault();
            phoneInput.reportValidity();
            return;
          }
          if (!form.checkValidity()) {
            ev.preventDefault();
            form.reportValidity();
          }
        });
        syncSource();
        validatePhoneField();
      })();
    </script>
    {% else %}
    <p><a class="btn-secondary" href="{{ url_for('index', ui_lang=ui_lang or 'es') }}">{% if ui_lang == 'en' %}← New scan{% else %}← Nuevo escaneo{% endif %}</a></p>
    {% endif %}

    {% if job_id %}
    <section class="card status" aria-live="polite">
      <h2>{% if ui_lang == 'en' %}Scan status{% else %}Estado del escaneo{% endif %}</h2>
      <p>{% if ui_lang == 'en' %}Job ID{% else %}ID del trabajo{% endif %}: <code>{{ job_id }}</code>
        <span class="badge badge-{{ status_css }}">{{ status_label }}</span>
      </p>
      {% if auth_panel %}
      <div class="report-auth">{{ auth_panel|safe }}</div>
      {% endif %}
      {% if report_link %}
      <div class="report-actions">
        <a class="btn-primary" href="{{ report_link }}" rel="noopener noreferrer" target="_blank">{% if ui_lang == 'en' %}Open your report{% else %}Abrir informe{% endif %}</a>
      </div>
      {% elif status == 'pending_review' and not access_granted %}
      <p class="status-note">{% if ui_lang == 'en' %}Your report is under CTH review. You will get access after release.{% else %}Tu informe está en revisión de CTH. Tendrás acceso cuando se publique.{% endif %}</p>
      {% elif status == 'pending_review' and access_granted %}
      <p class="status-note">{% if ui_lang == 'en' %}Report is ready for CTH review. Release it when appropriate.{% else %}Informe listo para revisión CTH. Publícalo cuando corresponda.{% endif %}</p>
      {% if show_release_form and release_csrf_token %}
      <form method="post" action="{{ url_for('release_report_browser', job_id=job_id) }}" class="report-release-form">
        <input type="hidden" name="csrf_token" value="{{ release_csrf_token }}">
        <button type="submit" class="btn-primary">{% if ui_lang == 'en' %}Release report{% else %}Publicar informe{% endif %}</button>
      </form>
      {% endif %}
      {% elif status == 'awaiting_nda' %}
      <p class="status-note">{% if ui_lang == 'en' %}Your submission is on hold until CTH confirms a signed NDA. We will start the scan after confirmation.{% else %}Tu solicitud está en espera hasta que CTH confirme un NDA firmado. Iniciaremos el escaneo tras la confirmación.{% endif %}</p>
      {% if show_nda_confirm_form and nda_confirm_csrf_token %}
      <form method="post" action="{{ url_for('confirm_nda_browser', job_id=job_id) }}" class="report-release-form">
        <input type="hidden" name="csrf_token" value="{{ nda_confirm_csrf_token }}">
        <button type="submit" class="btn-primary">{% if ui_lang == 'en' %}Confirm signed NDA{% else %}Confirmar NDA firmado{% endif %}</button>
      </form>
      {% endif %}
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
      <p><a class="btn-secondary" href="{{ url_for('job_status', job_id=job_id, ui_lang=ui_lang or 'es') }}">{% if ui_lang == 'en' %}Refresh status{% else %}Actualizar estado{% endif %}</a></p>
    </section>
    {% endif %}

    <footer class="site-footer">
      CLEANTECHHUB INTERNATIONAL S.L.
      <p class="tagline">Inspira. Actúa. Transforma.</p>
      <p class="photo-credit">{% if ui_lang == 'en' %}Hero photo: Valle del Cocora, Colombia — <a href="https://commons.wikimedia.org/wiki/File:Cocora_Valley.jpg" rel="noopener noreferrer" target="_blank">Cocora Valley</a> by Ricardo Gonzalez Arango (cropped and resized); <a href="https://creativecommons.org/licenses/by-sa/4.0/" rel="noopener noreferrer" target="_blank">CC BY-SA 4.0</a>.{% else %}Foto del encabezado: Valle del Cocora, Colombia — <a href="https://commons.wikimedia.org/wiki/File:Cocora_Valley.jpg" rel="noopener noreferrer" target="_blank">Cocora Valley</a> de Ricardo Gonzalez Arango (recortada y redimensionada); <a href="https://creativecommons.org/licenses/by-sa/4.0/" rel="noopener noreferrer" target="_blank">CC BY-SA 4.0</a>.{% endif %}</p>
    </footer>
  </main>
</body>
</html>"""