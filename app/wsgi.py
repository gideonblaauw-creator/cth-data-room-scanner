"""
WSGI middleware for reverse-proxy and path-prefix deployment.
"""

from __future__ import annotations

from typing import Callable


class ScriptNameMiddleware:
    """Strip a URL prefix from PATH_INFO and set SCRIPT_NAME for url_for()."""

    def __init__(self, app: Callable, script_name: str) -> None:
        self.app = app
        self.script_name = script_name.rstrip("/") if script_name else ""

    def __call__(self, environ, start_response):
        prefix = self.script_name
        if not prefix:
            header = (environ.get("HTTP_X_FORWARDED_PREFIX") or "").strip()
            if header:
                prefix = header.rstrip("/")
        if prefix:
            environ["SCRIPT_NAME"] = prefix
            path = environ.get("PATH_INFO") or ""
            if path == prefix:
                environ["PATH_INFO"] = "/"
            elif path.startswith(prefix + "/"):
                environ["PATH_INFO"] = path[len(prefix) :] or "/"
        return self.app(environ, start_response)