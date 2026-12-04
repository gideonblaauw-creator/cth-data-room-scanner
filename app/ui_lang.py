"""UI language (EN/ES) for public pages — cookie + query param."""

from __future__ import annotations

from flask import Request, Response, url_for

from scanner import config as scanner_config

UI_LANG_COOKIE = "cth_ui_lang"


def resolve_ui_lang(request: Request) -> str:
    """Prefer query param, then cookie, default Spanish."""
    q = request.args.get("ui_lang")
    if q in ("es", "en"):
        return q
    c = request.cookies.get(UI_LANG_COOKIE)
    if c in ("es", "en"):
        return c
    return "es"


def cookie_path() -> str:
    root = scanner_config.APPLICATION_ROOT
    return root if root else "/"


def attach_ui_lang_cookie(response: Response, ui_lang: str) -> Response:
    if ui_lang in ("es", "en"):
        response.set_cookie(
            UI_LANG_COOKIE,
            ui_lang,
            max_age=365 * 24 * 3600,
            samesite="Lax",
            path=cookie_path(),
        )
    return response


def lang_toggle_href(endpoint: str, ui_lang: str, **url_kwargs) -> str:
    return url_for(endpoint, ui_lang=ui_lang, **url_kwargs)