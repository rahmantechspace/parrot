"""API keys must survive restarts even when the macOS keychain refuses them (unsigned / rebuilt apps)."""
import os
import stat

from parrot import secrets


class DenyingKeyring:
    """What macOS does to an app that didn't create the keychain item."""

    def get_password(self, service, account):
        raise RuntimeError("Can't get password from keychain: (-128, 'Keychain Access Denied')")

    def set_password(self, service, account, value):
        raise RuntimeError("Can't store password on keychain: (-25244, 'Unknown Error')")

    def delete_password(self, service, account):
        raise RuntimeError("denied")


def _restart():
    secrets._memory.clear()


def test_key_is_remembered_when_the_keychain_refuses(tmp_path, monkeypatch):
    monkeypatch.setenv("PARROT_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("PARROT_KEY_FILE", "1")
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.setattr(secrets, "_keyring", lambda: DenyingKeyring())
    secrets.set_key("openai", "sk-test-1234567890abcd")
    _restart()                                            # Parrot quits and starts again
    assert secrets.get_key("openai") == "sk-test-1234567890abcd"
    f = tmp_path / "keys.json"
    if os.name != "nt":                                   # (Windows has no such permission bits)
        assert stat.S_IMODE(os.stat(f).st_mode) == 0o600  # only the user can read it
    secrets.set_key("openai", "")                         # removing the key removes the file
    _restart()
    assert secrets.get_key("openai") is None
    assert not f.exists()


def test_working_keychain_keeps_keys_out_of_files(tmp_path, monkeypatch):
    store = {}

    class GoodKeyring:
        def get_password(self, s, a):
            return store.get(a)

        def set_password(self, s, a, v):
            store[a] = v

        def delete_password(self, s, a):
            store.pop(a, None)

    monkeypatch.setenv("PARROT_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("PARROT_KEY_FILE", "1")
    monkeypatch.delenv("XAI_API_KEY", raising=False)
    monkeypatch.setattr(secrets, "_keyring", lambda: GoodKeyring())
    secrets.set_key("xai", "xai-abcdefghijklmnop")
    _restart()
    assert secrets.get_key("xai") == "xai-abcdefghijklmnop"
    assert not (tmp_path / "keys.json").exists()


def test_unsigned_mac_builds_never_touch_the_keychain(tmp_path, monkeypatch):
    """Running from source / unsigned: no keychain at all, so macOS never shows a permission prompt."""
    import sys

    import keyring
    monkeypatch.setattr(sys, "platform", "darwin")
    monkeypatch.delenv("PARROT_NO_KEYRING", raising=False)
    monkeypatch.setenv("PARROT_DATA_DIR", str(tmp_path))
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    monkeypatch.setattr(secrets, "_keyring_ok", None)
    secrets._signed_release.cache_clear()

    def boom(*a, **k):
        raise AssertionError("the keychain must not be touched")

    monkeypatch.setattr(keyring, "get_password", boom)
    monkeypatch.setattr(keyring, "set_password", boom)
    secrets.set_key("groq", "gsk_test_abcdefghijklmnop")
    _restart()
    assert secrets.get_key("groq") == "gsk_test_abcdefghijklmnop"
    assert (tmp_path / "keys.json").exists()
    secrets.set_key("groq", "")
    monkeypatch.setattr(secrets, "_keyring_ok", None)
