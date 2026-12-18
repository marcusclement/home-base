"""Browser login for WHOOP and Strava (OAuth 2.0 authorization code flow).

1. Start a one-time listener on 127.0.0.1.
2. Open the provider's consent page, with a random `state` value.
3. The provider redirects back to the listener with a code (or an error).
4. Swap the code for tokens and keep only the refresh token, in the Keychain.

Each user registers their own developer app, so the client ID and secret are theirs.
Nothing here prints a secret or a token.
"""

import base64
import hashlib
import secrets
import threading
import webbrowser
from collections.abc import Callable
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qs, urlencode, urlparse

import httpx

from homebase.http import new_client, request
from homebase.tokens import TokenStore

DEFAULT_PORT = 8723
TIMEOUT_S = 300


@dataclass(frozen=True)
class Provider:
    name: str
    authorize_url: str
    token_url: str
    scope: str
    state_chars: int = 32
    pkce: bool = False  # proof key: the code is useless without a secret only this run knows
    extra: tuple[tuple[str, str], ...] = ()  # more authorize parameters


PROVIDERS = {
    "whoop": Provider(
        "WHOOP", "https://api.prod.whoop.com/oauth/oauth2/auth",
        "https://api.prod.whoop.com/oauth/oauth2/token",
        "offline read:sleep read:recovery read:cycles",
        state_chars=8,  # WHOOP: "The state parameter must be eight characters long"
    ),
    "strava": Provider(
        "Strava", "https://www.strava.com/oauth/authorize", "https://www.strava.com/oauth/token",
        "read,activity:read_all",
    ),
    "google": Provider(
        "Google Calendar", "https://accounts.google.com/o/oauth2/v2/auth",
        "https://oauth2.googleapis.com/token",
        "https://www.googleapis.com/auth/calendar.readonly",
        pkce=True,
        # offline: return a refresh token; consent: return it again on a repeat login
        extra=(("access_type", "offline"), ("prompt", "consent")),
    ),
}


class OAuthError(RuntimeError):
    pass


def redirect_uri(port: int) -> str:
    return f"http://127.0.0.1:{port}/callback"


def pkce_challenge(verifier: str) -> str:
    digest = hashlib.sha256(verifier.encode()).digest()
    return base64.urlsafe_b64encode(digest).rstrip(b"=").decode()


def authorize_url(provider: Provider, client_id: str, port: int, state: str,
                  verifier: str | None = None) -> str:
    params = {"client_id": client_id, "redirect_uri": redirect_uri(port), "response_type": "code",
              "scope": provider.scope, "state": state, **dict(provider.extra)}
    if verifier:
        params |= {"code_challenge": pkce_challenge(verifier), "code_challenge_method": "S256"}
    return f"{provider.authorize_url}?{urlencode(params)}"


def wait_for_code(port: int, state: str, timeout: float, ready: threading.Event | None = None) -> str:
    """Serve 127.0.0.1:port until the provider redirects to /callback. Returns the code."""
    result: dict = {}

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            url = urlparse(self.path)
            if url.path != "/callback":
                self.send_error(404)
                return
            q = {k: v[0] for k, v in parse_qs(url.query).items()}
            if not secrets.compare_digest(q.get("state", ""), state):
                result["error"] = "The login reply didn't match this request (state mismatch)."
            elif "error" in q:
                result["error"] = f"Login was not approved ({q['error']})."
            elif "code" not in q:
                result["error"] = "The login reply had no code."
            else:
                result["code"] = q["code"]
            ok = "code" in result
            body = ("<h2>Home Base is connected. You can close this tab.</h2>" if ok else
                    "<h2>Home Base login failed. Check your terminal.</h2>").encode()
            self.send_response(200 if ok else 400)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):  # keep codes out of the terminal
            pass

    try:
        server = HTTPServer(("127.0.0.1", port), Handler)
    except OSError as e:
        raise OAuthError(f"Port {port} is busy. Try --port with another number.") from e
    server.timeout = 1
    deadline = threading.Event()
    timer = threading.Timer(timeout, deadline.set)
    timer.start()
    if ready:
        ready.set()
    try:
        while not result and not deadline.is_set():
            server.handle_request()
    finally:
        timer.cancel()
        server.server_close()
    if "error" in result:
        raise OAuthError(result["error"])
    if "code" not in result:
        raise OAuthError(f"No login reply within {int(timeout)} seconds.")
    return result["code"]


def exchange_code(provider: Provider, client: httpx.Client, client_id: str, client_secret: str,
                  code: str, port: int, verifier: str | None = None) -> dict:
    data = {"grant_type": "authorization_code", "code": code, "redirect_uri": redirect_uri(port),
            "client_id": client_id, "client_secret": client_secret}
    if verifier:
        data["code_verifier"] = verifier
    response = request(client, "POST", provider.token_url, data=data)
    if response.status_code != 200:
        detail = response.json().get("error_description") if response.headers.get(
            "content-type", "").startswith("application/json") else None
        raise OAuthError(f"{provider.name} rejected the login ({response.status_code}"
                         f"{': ' + detail if detail else ''}). Check the client ID and secret.")
    data = response.json()
    if not data.get("refresh_token"):
        raise OAuthError(f"{provider.name} returned no refresh token. Check the app's scopes.")
    granted = data.get("scope")
    if granted is not None and provider.pkce and provider.scope not in granted.split():
        # Google lets people untick a scope on the consent page
        raise OAuthError(f"{provider.name} access was not granted. Allow it on the consent page.")
    return data


def login(key: str, client_id: str, client_secret: str, *, port: int = DEFAULT_PORT,
          tokens: TokenStore | None = None, open_browser: Callable[[str], object] = webbrowser.open,
          client: httpx.Client | None = None, timeout: float = TIMEOUT_S) -> None:
    """Run the whole flow and store the refresh token. Raises OAuthError with a readable reason."""
    provider = PROVIDERS[key]
    if not client_id or not client_secret:
        raise OAuthError(f"Set the {provider.name} client ID and secret first (homebase init).")
    state = secrets.token_urlsafe(provider.state_chars)[:provider.state_chars]
    verifier = secrets.token_urlsafe(64) if provider.pkce else None
    url = authorize_url(provider, client_id, port, state, verifier)
    ready = threading.Event()
    opener = threading.Thread(target=lambda: ready.wait(5) and open_browser(url), daemon=True)
    opener.start()
    print(f"Opening {provider.name} in your browser. If it doesn't open, visit:\n{url}")
    code = wait_for_code(port, state, timeout, ready)
    with client or new_client() as c:
        data = exchange_code(provider, c, client_id, client_secret, code, port, verifier)
    (tokens or TokenStore()).set(key, data["refresh_token"])
