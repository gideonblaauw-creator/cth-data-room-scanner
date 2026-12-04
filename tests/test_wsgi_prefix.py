"""ScriptNameMiddleware respects X-Forwarded-Prefix when APPLICATION_ROOT is unset."""

from __future__ import annotations

from app.wsgi import ScriptNameMiddleware


def _call_middleware(prefix_env: str, path: str, forwarded: str | None = None):
    captured = {}

    def app(environ, start_response):
        captured["SCRIPT_NAME"] = environ.get("SCRIPT_NAME")
        captured["PATH_INFO"] = environ.get("PATH_INFO")
        start_response("200 OK", [])
        return [b"ok"]

    mw = ScriptNameMiddleware(app, prefix_env)
    environ = {
        "PATH_INFO": path,
        "REQUEST_METHOD": "GET",
    }
    if forwarded is not None:
        environ["HTTP_X_FORWARDED_PREFIX"] = forwarded
    list(mw(environ, lambda *a: None))
    return captured


def test_env_prefix_strips_path():
    out = _call_middleware("/dataroom", "/dataroom/scan")
    assert out["SCRIPT_NAME"] == "/dataroom"
    assert out["PATH_INFO"] == "/scan"


def test_forwarded_prefix_fallback():
    out = _call_middleware("", "/dataroom/status/abc", forwarded="/dataroom")
    assert out["SCRIPT_NAME"] == "/dataroom"
    assert out["PATH_INFO"] == "/status/abc"