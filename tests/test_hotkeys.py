"""The rules for shortcuts a user may pick."""
import pytest

from parrot.backend.platform.hotkeys import HotkeyError, check_user_shortcut


def test_ctrl_space_is_allowed_on_a_mac_unless_macos_uses_it_for_keyboard_languages():
    free = lambda mods, key: None
    taken = lambda mods, key: "Select the previous input source"
    check_user_shortcut("ctrl+space", "darwin", mac_taken=free)               # switched off in macOS: fine
    with pytest.raises(HotkeyError) as e:
        check_user_shortcut("ctrl+space", "darwin", mac_taken=taken)
    assert "Input Sources" in str(e.value) and "Select the previous input source" in str(e.value)


def test_only_the_two_language_shortcuts_are_looked_up(monkeypatch):
    from parrot.backend.platform import hotkeys
    assert hotkeys.mac_input_source_shortcut({"alt"}, "space") is None
    assert hotkeys.mac_input_source_shortcut({"ctrl"}, "k") is None


def test_shortcuts_the_system_keeps_are_refused():
    for combo, platform in (("alt+space", "win32"), ("win+space", "win32"), ("cmd+space", "darwin"),
                            ("win+space", "darwin")):
        with pytest.raises(HotkeyError):
            check_user_shortcut(combo, platform, mac_taken=lambda mods, key: None)
    check_user_shortcut("ctrl+space", "win32")
    check_user_shortcut("alt+space", "darwin", mac_taken=lambda mods, key: None)
