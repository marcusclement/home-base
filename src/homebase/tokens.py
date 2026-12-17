"""Refresh token storage in the OS keychain (macOS Keychain, Windows Credential Locker,
Secret Service on Linux) via the keyring library.

Tokens never touch the vault or the repo.
"""

import keyring

SERVICE = "homebase"


class TokenStore:
    def get(self, provider: str) -> str | None:
        return keyring.get_password(SERVICE, f"{provider}_refresh_token")

    def set(self, provider: str, token: str) -> None:
        keyring.set_password(SERVICE, f"{provider}_refresh_token", token)
