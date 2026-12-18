import os
import socket
import stat
import threading
import urllib.error
import urllib.request
from urllib.parse import parse_qs, urlencode, urlparse

import httpx
import pytest
import respx

from homebase import oauth
from homebase.init import run_init


class FakeTokens:
    def __init__(self):
        self.saved = {}

    def set(self, provider, token):
        self.saved[provider] = token

    def get(self, provider):
        return self.saved.get(provider)


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def browser(**reply):
    """A fake browser: approves on the consent page, which redirects back with `reply`."""
    seen = {}

    def open_url(url):
        q = {k: v[0] for k, v in parse_qs(urlparse(url).query).items()}
        seen.update(q)
        params = {"state": q["state"], **reply} if "state" not in reply else reply
        try:
            urllib.request.urlopen(f"{q['redirect_uri']}?{urlencode(params)}", timeout=5)
        except urllib.error.HTTPError:
            pass  # the listener answers 400 on a failed login
        except OSError as e:  # surface it, or the test only shows a timeout
            seen["browser_error"] = repr(e)
            raise
    return open_url, seen


def login(provider="whoop", reply=None, status=200, body=None, timeout=5):
    port, tokens = free_port(), FakeTokens()
    open_url, seen = browser(**(reply or {"code": "abc"}))
    with respx.mock:
        route = respx.post(oauth.PROVIDERS[provider].token_url).mock(
            return_value=httpx.Response(status, json=body or {"refresh_token": "r1", "access_token": "a1"}))
        oauth.login(provider, "id", "secret", port=port, tokens=tokens, open_browser=open_url,
                    client=httpx.Client(), timeout=timeout)
    return tokens, seen, route


@pytest.mark.parametrize("provider, state_len", [("whoop", 8), ("strava", 32), ("google", 32)])
def test_login_stores_refresh_token(provider, state_len):
    tokens, seen, route = login(provider)
    assert tokens.saved == {provider: "r1"}
    assert len(seen["state"]) == state_len and seen["client_id"] == "id"
    sent = parse_qs(route.calls[0].request.content.decode())
    assert sent["code"] == ["abc"] and sent["grant_type"] == ["authorization_code"]
    if provider == "google":  # PKCE: the verifier sent at the end matches the challenge at the start
        assert seen["code_challenge"] == oauth.pkce_challenge(sent["code_verifier"][0])
        assert seen["code_challenge_method"] == "S256" and seen["access_type"] == "offline"
    else:
        assert "code_verifier" not in sent and "code_challenge" not in seen


def test_google_scope_unticked_is_rejected():
    with pytest.raises(oauth.OAuthError, match="not granted"):
        login("google", body={"refresh_token": "r1", "scope": "openid"})


@pytest.mark.parametrize("reply, message", [
    ({"code": "abc", "state": "wrong-state"}, "state mismatch"),
    ({"error": "access_denied"}, "not approved"),
])
def test_bad_redirects_are_rejected(reply, message):
    with pytest.raises(oauth.OAuthError, match=message):
        login(reply=reply)


def test_rejected_exchange_explains():
    with pytest.raises(oauth.OAuthError, match="rejected the login \\(400: bad secret\\)"):
        login(status=400, body={"error_description": "bad secret"})


def test_times_out_without_a_reply():
    with pytest.raises(oauth.OAuthError, match="No login reply"):
        oauth.login("strava", "id", "secret", port=free_port(), tokens=FakeTokens(),
                    open_browser=lambda url: None, timeout=1)


def test_busy_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        s.listen()
        with pytest.raises(oauth.OAuthError, match="busy"):
            oauth.wait_for_code(s.getsockname()[1], "state123", 1)


def test_missing_credentials():
    with pytest.raises(oauth.OAuthError, match="homebase init"):
        oauth.login("whoop", "", "", tokens=FakeTokens())


# ---- init ----

def scripted(*answers):
    it = iter(answers)
    return lambda prompt: next(it)


def test_init_sets_up_everything(tmp_path):
    vault = tmp_path / "vault"
    (vault / ".obsidian").mkdir(parents=True)
    config = tmp_path / "config"
    logins = []
    code = run_init(config, ask=scripted(str(vault), "y", "whoop-id", "y", "", "", "n"),
                    ask_secret=scripted("whoop-secret"),
                    login=lambda key, cid, secret, port: logins.append((key, cid, secret)))
    assert code == 0
    env = (config / ".env").read_text()
    assert str(vault) in env and "whoop-id" in env and "whoop-secret" in env
    assert stat.S_IMODE(os.stat(config / ".env").st_mode) == 0o600
    assert "[habits]" in (config / "config.toml").read_text()
    assert "homebase_render" in (vault / "Templates" / "Home Base startup.md").read_text()
    assert logins == [("whoop", "whoop-id", "whoop-secret")]  # Strava and Google skipped


def test_init_keeps_existing_files(tmp_path):
    vault = tmp_path / "vault"
    (vault / ".obsidian").mkdir(parents=True)
    (vault / "Templates").mkdir()
    (vault / "Templates" / "Home Base startup.md").write_text("mine")
    config = tmp_path / "config"
    config.mkdir()
    (config / "config.toml").write_text("# mine")
    assert run_init(config, vault_arg=str(vault), ask=scripted("", "", "", "n"), ask_secret=scripted(),
                    login=None) == 0
    assert (config / "config.toml").read_text() == "# mine"
    assert (vault / "Templates" / "Home Base startup.md").read_text() == "mine"


def test_init_rejects_a_missing_vault(tmp_path):
    assert run_init(tmp_path / "c", vault_arg=str(tmp_path / "nope"), ask=scripted()) == 1
    assert not (tmp_path / "c").exists()


def test_threads_cleaned_up():
    assert not [t for t in threading.enumerate() if isinstance(t, threading.Timer)]


def test_init_turns_on_the_briefing(tmp_path):
    vault = tmp_path / "vault"
    (vault / ".obsidian").mkdir(parents=True)
    config = tmp_path / "config"
    assert run_init(config, vault_arg=str(vault), ask=scripted("n", "", "", "", "y"),
                    ask_secret=scripted("sk-test"), login=None) == 0
    assert "ANTHROPIC_API_KEY='sk-test'" in (config / ".env").read_text()
    toml = (config / "config.toml").read_text()
    assert "\n[briefing]\n" in toml
    import tomllib
    assert "briefing" in tomllib.loads(toml)


def test_every_provider_has_an_auth_command(capsys):
    from homebase import cli, oauth

    with pytest.raises(SystemExit):
        cli.main(["auth", "--help"])
    out = capsys.readouterr().out
    for name in oauth.PROVIDERS:
        assert name in out
