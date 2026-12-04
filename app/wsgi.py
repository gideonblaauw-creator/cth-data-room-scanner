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
        if self.script_name:
            environ["SCRIPT_NAME"] = self.script_name
            path = environ.get("PATH_INFO") or ""
            if path == self.script_name:
                environ["PATH_INFO"] = "/"
            elif path.startswith(self.script_name + "/"):
                environ["PATH_INFO"] = path[len(self.script_name) :] or "/"
        return self.app(environ, start_response)