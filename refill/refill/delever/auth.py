"""Sign in to Delever MCP with OAuth (browser, PKCE). The owner signs in himself; Refill never sees a password.

`uv run refill delever-login` opens mcp.delever.uz in the browser, the owner signs in, and the tokens are saved
to var/delever_oauth.json (git-ignored, never printed). Later runs refresh the token silently. If DELEVER_MCP_KEY
is set in .env, the key is used instead and no sign-in is needed.
"""
from __future__ import annotations

import asyncio
import json
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qs, urlparse

from ..config import VAR_DIR, env

CALLBACK_PORT = int(env("DELEVER_OAUTH_PORT", "8719") or 8719)
REDIRECT_URI = f"http://127.0.0.1:{CALLBACK_PORT}/callback"


def token_file():
    VAR_DIR.mkdir(parents=True, exist_ok=True)
    return VAR_DIR / "delever_oauth.json"


def signed_in() -> bool:
    f = token_file()
    if not f.exists():
        return False
    try:
        return bool(json.loads(f.read_text(encoding="utf-8")).get("tokens"))
    except Exception:
        return False


class FileTokenStorage:
    """mcp TokenStorage backed by one JSON file in var/ (tokens + the registered client info)."""

    def _read(self) -> dict:
        f = token_file()
        return json.loads(f.read_text(encoding="utf-8")) if f.exists() else {}

    def _write(self, key: str, value: dict) -> None:
        data = self._read()
        data[key] = value
        token_file().write_text(json.dumps(data), encoding="utf-8")

    async def get_tokens(self):
        from mcp.shared.auth import OAuthToken
        t = self._read().get("tokens")
        return OAuthToken.model_validate(t) if t else None

    async def set_tokens(self, tokens) -> None:
        self._write("tokens", tokens.model_dump(mode="json", exclude_none=True))

    async def get_client_info(self):
        from mcp.shared.auth import OAuthClientInformationFull
        c = self._read().get("client")
        return OAuthClientInformationFull.model_validate(c) if c else None

    async def set_client_info(self, client_info) -> None:
        self._write("client", client_info.model_dump(mode="json", exclude_none=True))


class _Callback:
    """One-shot local HTTP server that receives ?code=...&state=... from the browser redirect."""

    def __init__(self) -> None:
        self.result: dict | None = None
        self.done = threading.Event()
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):  # noqa: N802
                q = parse_qs(urlparse(self.path).query)
                if "code" in q or "error" in q:
                    outer.result = {k: v[0] for k, v in q.items()}
                    outer.done.set()
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.end_headers()
                self.wfile.write("<h3>Refill: Delever sign-in done. You can close this tab.</h3>".encode())

            def log_message(self, *a):  # keep codes out of the console
                pass

        self.server = HTTPServer(("127.0.0.1", CALLBACK_PORT), Handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    async def wait(self, timeout: float = 300):
        from mcp.shared.auth import AuthorizationCodeResult
        ok = await asyncio.to_thread(self.done.wait, timeout)
        self.server.shutdown()
        if not ok or not self.result or "code" not in self.result:
            raise RuntimeError(f"Delever sign-in did not finish: {(self.result or {}).get('error', 'timeout')}")
        return AuthorizationCodeResult(code=self.result["code"], state=self.result.get("state"))


def provider(server_url: str, interactive: bool):
    from mcp.client.auth import OAuthClientProvider
    from mcp.shared.auth import OAuthClientMetadata

    meta = OAuthClientMetadata(client_name="Refill (read-only analytics)", redirect_uris=[REDIRECT_URI],
                               grant_types=["authorization_code", "refresh_token"], response_types=["code"],
                               scope="mcp offline_access", token_endpoint_auth_method="none")
    cb: dict = {}

    async def redirect(url: str) -> None:
        if not interactive:
            raise RuntimeError("Delever is not signed in: run `uv run refill delever-login` on this machine first")
        cb["server"] = _Callback()
        print("Opening Delever sign-in in your browser. If it does not open, paste this link into the browser:")
        print(url)
        webbrowser.open(url)

    async def callback():
        return await cb["server"].wait()

    return OAuthClientProvider(server_url=server_url, client_metadata=meta, storage=FileTokenStorage(),
                               redirect_handler=redirect, callback_handler=callback)
