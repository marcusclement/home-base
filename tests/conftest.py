import pytest


@pytest.fixture(autouse=True)
def isolate_from_real_setup(monkeypatch, tmp_path):
    """No test may read the real config or .env, or call the Anthropic API with a real key."""
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.setenv("HOMEBASE_CONFIG", str(tmp_path / "no-config.toml"))
    empty_env = tmp_path / "empty.env"
    empty_env.touch()
    monkeypatch.setenv("HOMEBASE_ENV_FILE", str(empty_env))  # found first, so the real one isn't
    monkeypatch.setattr("homebase.config.CONFIG_DIR", tmp_path)
